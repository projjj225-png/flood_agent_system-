"""Run after python -m src.weather_level_data. All writes confined to outputs/weather_level."""
import hashlib
import json
from datetime import datetime, timedelta
import numpy as np
import torch
from sklearn.linear_model import Ridge
from src.hydro_analysis import load_analysis_inputs
from src.river_lstm_forecast import _readings
from src.weather_level_data import DATA, OUT, IST, ROOT
from src.weather_level_model import WeatherLSTM, FEATURES, H, inputs, normalize, predict


def targets(times, readings):
    # A training or validation origin never borrows a label from the next split.
    return np.array([[readings.get(t+timedelta(hours=h), np.nan)
                      if (t+timedelta(hours=h)).year <= max(2023, t.year) else np.nan
                      for h in H] for t in times])


def metrics(y, p, radius):
    err = p-y
    return dict(samples=len(y), mae_m=float(abs(err).mean()), rmse_m=float(np.sqrt(np.mean(err**2))),
                r2=float(1-np.sum(err**2)/np.sum((y-y.mean())**2)) if y.std() else None,
                coverage=float(np.mean(abs(err)<=radius)), half_width_m=float(radius))


def interval(errors):
    return np.sort(abs(errors))[min(len(errors), int(np.ceil(.90*(len(errors)+1))))-1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def train():
    torch.set_num_threads(2)
    torch.manual_seed(42)
    data = load_analysis_inputs()
    if not data["loaded"]["UPPER_ANICUT"]["identity"]["verified"]:
        raise ValueError("Gauge identity not verified")
    observations = data["qc"]["UPPER_ANICUT"][0]
    if not data["raw"].samefile(ROOT/"data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv") or any(o.get("source_type") not in (None,"historical") for o in observations):
        raise ValueError("Historical CWC labels required")
    levels = _readings(observations)
    def archive(site):
        return [json.loads((DATA/f"{site}_{year}.json").read_text()) for year in range(2021,2026)]
    times, x = inputs(archive("upper_anicut"), archive("musiri"), datetime(2026,1,1,tzinfo=IST))
    y = targets(times, levels)
    keep = np.isfinite(y).any(axis=1)
    times = np.array(times)[keep]
    x, y = x[keep], y[keep]
    years = np.array([t.year for t in times])
    train, val, test = years<=2023, years==2024, years==2025
    mean, scale = x[train].mean((0,1)), x[train].std((0,1)).clip(.001)
    center, spread = float(np.nanmean(y[train])), float(np.nanstd(y[train]))
    z = normalize(x, mean, scale)
    model = WeatherLSTM()
    optimizer = torch.optim.AdamW(model.parameters(), lr=.003)
    tx = torch.from_numpy(z[train])
    ty = torch.tensor((y[train]-center)/spread, dtype=torch.float32)
    valid = torch.isfinite(ty)
    losses = []
    # Fixed training budget, no fitting or checkpoint selection on calibration/test data.
    for epoch in range(20):
        model.train()
        total = 0
        for idx in torch.randperm(len(tx)).split(128):
            optimizer.zero_grad()
            mask = valid[idx]
            loss = torch.nn.functional.smooth_l1_loss(model(tx[idx])[mask], ty[idx][mask], beta=.3)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
            optimizer.step()
            total += loss.item()*int(mask.sum())
        losses.append(total/int(valid.sum()))
        print(epoch+1, losses[-1], flush=True)
    p = predict(model,z,center,spread)
    # Weather ablation preserves every calendar feature, replacing standardized weather by training means.
    muted = z.copy()
    muted[:,:,:-4] = 0
    ablated = predict(model,muted,center,spread)
    weather = np.column_stack([z[:,-1,:-4],z[:,:,:-4].mean(1)])
    rows = []
    for j,h in enumerate(H):
        present = np.isfinite(y[:,j])
        tr, va, te = [present & split for split in (train,val,test)]
        month = np.array([(t+timedelta(hours=h)).month for t in times])
        med = [np.median(y[tr & (month==m),j]) for m in range(1,13)]
        seasonal = np.array(med)[month-1]
        ridge = Ridge(alpha=100).fit(weather[tr],y[tr,j]).predict(weather)
        comparisons = {}
        for name, values in {"lstm":p[:,j],"month_median":seasonal,"weather_ridge":ridge,
                             "calendar_only_ablation":ablated[:,j]}.items():
            radius = interval(values[va]-y[va,j])
            comparisons[name] = {k:metrics(y[m,j],values[m],radius) for k,m in
                                 (("validation",va),("test",te))}
        rows.append(dict(hours=h, train_samples=int(tr.sum()), models=comparisons))
    # First complete held-out origin each month, selected without reference to error.
    examples = []
    for month_id in range(1,13):
        matches = np.flatnonzero(test & np.isfinite(y).all(1) &
                                np.array([t.month==month_id for t in times]))
        if len(matches):
            i = matches[0]
            examples.append(dict(origin=times[i].isoformat(), points=[
                dict(time=(times[i]+timedelta(hours=h)).isoformat(),hours=h,
                     level_m=float(y[i,j]),predicted_m=float(p[i,j])) for j,h in enumerate(H)]))
    # Retain the original skill screen independently of research visibility.
    checks = {}
    for split in ("validation","test"):
        scores = [r["models"]["lstm"][split] for r in rows]
        checks[split+"_positive_r2"] = all(s["r2"] is not None and s["r2"]>0 for s in scores)
        for baseline in ("month_median","weather_ridge","calendar_only_ablation"):
            checks[split+"_beats_"+baseline] = bool(np.mean([s["mae_m"] for s in scores]) <
                np.mean([r["models"][baseline][split]["mae_m"] for r in rows]))
    OUT.mkdir(exist_ok=True,parents=True)
    # Independent, QC-only seasonal fallback. It is never an input to held-out evaluation.
    calendar = [[t.astimezone(IST).isoformat(), v] for t,v in levels.items()
                if t.astimezone(IST).minute == 0 and 2021 <= t.astimezone(IST).year <= 2025]
    (OUT/"seasonal_levels.json").write_text(json.dumps(calendar,allow_nan=False))
    cp = OUT/"weather_direct.pt"
    torch.save(dict(state=model.state_dict(),mean=torch.from_numpy(mean),scale=torch.from_numpy(scale),
                    center=center,spread=spread,features=FEATURES,horizons=H),cp)
    paths = [*sorted(DATA.glob("*.json")),data["raw"], ROOT/"config/river_qc.json", ROOT/"config/cwc_stations.json"]
    report = dict(created=datetime.now(IST).isoformat(),checkpoint_sha256=digest(cp),features=FEATURES,
                  sources={path.name:digest(path) for path in paths},qc_levels=len(levels),
                  aligned_levels=int(np.isfinite(y[:,0]).sum()),loss=losses,horizons=rows,
                  examples=examples,checks=checks,display=all(checks.values()),operational=False)
    (OUT/"metrics.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(checks)
    for row in rows:
        print(row["hours"],[(k,round(v["validation"]["mae_m"],3),round(v["test"]["mae_m"],3)) for k,v in row["models"].items()])


if __name__ == "__main__":
    train()
