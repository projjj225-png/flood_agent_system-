"""Research only. Exact timestamp joins, separate missingness flags, direct horizon deltas."""
import json
import math
from datetime import datetime, timedelta, timezone
from src import river_lstm_forecast as f
from src.hydro_analysis import load_analysis_inputs


def rain(name, lat, lon):
    raw = json.loads((f.ROOT / "data/cwc" / (name+"_rain.json")).read_text())
    assert raw["resource_id"] == "c3bc98eb-53f8-4e2d-9e24-fb613d6ae8f3"
    series = {}
    for r in raw["records"]:
        if (r["Agency"] != "CWC" or r["Station"] != name.replace("_", " ")
                or abs(float(r["Latitude"])-lat) > .001 or abs(float(r["Longitude"])-lon) > .001):
            raise ValueError("Rain gauge identity mismatch")
        t = datetime.strptime(r["Data Acquisition Time"], "%d-%m-%Y %H:%M").replace(
            tzinfo=timezone(timedelta(hours=5, minutes=30)))
        try:
            v = float(r["Telemetry Hourly Rainfall (mm)"])
        except (TypeError, ValueError):
            continue
        if math.isfinite(v) and v >= 0:
            series.setdefault(t, set()).add(v)
    return {t: next(iter(v)) for t,v in series.items() if len(v)==1}


def train():
    np, torch, _, nn = f._deps()
    data = load_analysis_inputs()
    if not all(data["loaded"][k]["identity"]["verified"] for k in data["qc"]):
        raise ValueError("Station verification failed")
    a = data["qc"]["UPPER_ANICUT"][0]
    bounds = f.partitions(a)
    levels = f._readings(a)
    gauges = [levels, {o["observed_at"]:o["river_level_m"] for o in data["qc"]["MUSIRI"][0]},
              rain("UPPER_ANICUT",10.88861111,78.58), rain("MUSIRI",10.93805556,78.44027778)]
    scales = []
    for gauge in gauges:
        values = [v for t,v in gauge.items() if bounds["train"][0]<=t<=bounds["train"][1]]
        scales.append((min(values),max(values)-min(values) or 1))
    # A masked placeholder never represents measured zero rainfall.
    features = {t:[(g[t]-lo)/width if t in g else 0. for g,(lo,width) in zip(gauges,scales)]
                + [float(t in g) for g in gauges[1:]] for t in levels}
    out = f.MODEL_DIR/"research"
    out.mkdir(exist_ok=True,parents=True)
    for w in f.CONFIG["lookback_windows"]:
        parts = f.sample_parts(a,w,bounds)
        tensors, coverage = {}, {}
        for k,rows in parts.items():
            x = torch.tensor([[features[s["origin"]-timedelta(hours=i)] for i in reversed(range(w))]
                              for s in rows],dtype=torch.float32)
            coverage[k] = x[:,:,4:].amax(1).sum(0).tolist()
            y = torch.zeros(len(rows),5)
            mask = torch.zeros_like(y,dtype=torch.bool)
            for j,h in enumerate(f.HORIZONS):
                valid = {s["origin"] for s in f._pairs(rows,levels,h,bounds[k][1])}
                for i,s in enumerate(rows):
                    if s["origin"] in valid:
                        mask[i,j] = True
                        y[i,j] = levels[s["origin"]+timedelta(hours=h)]-s["window"][-1]
            tensors[k] = x,y,mask
        torch.manual_seed(42)
        model = f._network(nn,7,5)
        opt = torch.optim.Adam(model.parameters(),lr=.001)
        best, stale, history = math.inf,0,[]
        path = out/f"multivariate_{w}h.pt"
        for epoch in range(f.CONFIG["epochs"]):
            model.train()
            x,y,m = tensors["train"]
            total = 0.
            for i in range(0,len(x),256):
                sl = slice(i,i+256)
                opt.zero_grad()
                errors = (model(x[sl])-y[sl])[m[sl]].square()
                errors.mean().backward()
                opt.step()
                total += errors.detach().sum().item()
            model.eval()
            with torch.no_grad():
                x,v,mask = tensors["validation"]
                loss = (model(x)-v)[mask].square().mean().item()
            history.append([total/m.sum().item(),loss])
            if loss < best:
                best,stale = loss,0
                torch.save(dict(state_dict=model.state_dict(),scales=scales,window=w,
                                features=["level","musiri","rain","musiri_rain","musiri_present",
                                          "rain_present","musiri_rain_present"]),path)
            else:
                stale += 1
                if stale >= f.CONFIG["early_stopping_patience"]:
                    break
        model.load_state_dict(torch.load(path,weights_only=True)["state_dict"])
        report = dict(history_mse_m2=history,windows_with_musiri_localrain_upstreamrain=coverage)
        records = []
        for k in ("validation","test"):
            x,y,m = tensors[k]
            with torch.no_grad():
                pred = model(x).numpy()
            report[k] = {}
            for j,h in enumerate(f.HORIZONS):
                rows = [s for i,s in enumerate(parts[k]) if m[i,j]]
                base = np.array([s["window"][-1] for s in rows])
                actual = [levels[s["origin"]+timedelta(hours=h)] for s in rows]
                p = pred[m[:,j].numpy(),j]+base
                report[k][str(h)] = f._metric(p,actual,base)
                if k=="test":
                    records.extend([s["origin"].isoformat(),h,a,float(b)] for s,a,b in zip(rows,actual,p))
        report["test_origin_hours_actual_predicted"] = records
        f._save_json(path.with_suffix(".json"),report)
        print(w, coverage,flush=True)


if __name__ == "__main__":
    train()
