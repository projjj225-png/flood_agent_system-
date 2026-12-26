"""Offline Upper Anicut checkpoint audit. Run with python -m src.lstm_validation."""
import csv
import hashlib
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import torch
from torch import nn

from src import rolling_forecast as rf
from src.gauge_inference import GaugeModel, CHECKPOINT, HOURS

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "outputs/river_lstm/validation_candidates"
H = timedelta(hours=1)
SITE = "UPPER_ANICUT"


def write_csv(name, rows):
    with (ROOT/name).open("w", encoding="utf8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def dataset():
    data = rf.load_analysis_inputs()
    station = data["loaded"][SITE]
    assert station["identity"]["verified"]
    accepted, rejected, qc = data["qc"][SITE]
    levels = rf.f._readings(accepted)
    bounds = rf.f.partitions(accepted)
    _, meta = rf.f.continuous_samples(accepted, 12)
    original = json.loads((rf.OUT/"report.json").read_text())
    assert original["fingerprint"] == meta["data_fingerprint"]
    digest = hashlib.sha256(data["raw"].read_bytes()).hexdigest()
    assert digest == json.loads((ROOT/"data/cwc/upper_anicut_station.json").read_text())["raw_file"]["sha256"]
    raw = station["observations"]
    dates = {o["observed_at"] for o in raw}
    lines = ["# Upper Anicut data quality", "",
        f"CWC-labelled Cauvery telemetry, Tamil Nadu. Raw file SHA-256 `{digest}` matches the station manifest.",
        f"Station rows {station['rows_read']}. Distinct parsed observations before level QC {len(raw)}. Rejected by level QC {len(rejected)}. Accepted {len(levels)}.",
        f"Parser counts `{json.dumps(station['counts'])}`.",
        f"Level QC counts `{json.dumps({k:v for k,v in qc.items() if k.startswith('rejected')})}`.",
        f"Raw range {min(o['river_level_m'] for o in raw)} to {max(o['river_level_m'] for o in raw)} m. Accepted range {min(levels.values())} to {max(levels.values())} m.",
        "","| Year | Parsed | Accepted | Missing raw clock hours | Hours without accepted data | Off-hour timestamps |",
        "|---|---:|---:|---:|---:|---:|"]
    for year in range(2021,2026):
        start = datetime(year,1,1,tzinfo=min(dates).tzinfo)
        hours = int((start.replace(year=year+1)-start)/H)
        obs = {t for t in dates if t.year==year}
        # Count an occupied hour once even when the feed uses :30 rather than :00.
        occupied = lambda ts: len({t.replace(minute=0,second=0,microsecond=0) for t in ts})
        good = obs.intersection(levels)
        lines.append(f"|{year}|{len(obs)}|{len(good)}|{hours-occupied(obs)}|{hours-occupied(good)}|{sum(t.minute!=0 for t in obs)}|")
    lines += ["",f"Accepted series has {meta['continuous_runs']} runs, {meta['gaps_over_one_hour']} gaps over one hour and {meta['long_gaps_over_3h']} over three hours. Longest run {meta['longest_continuous_run_hours']} hours. Largest interval {meta['maximum_observation_gap_hours']} hours.",
        "Calendar counts include uncovered year boundaries. Forecasts require exact one-hour steps, including consistent minute offsets. No interpolation or synthetic data.",
        "The registry checks station identity and coordinates (10.88861111 N, 78.58 E). The manifest reports consistent zero-gauge RL 72.6000 m. The level datum is unstated and IST is assumed. No gauge offset was applied. The original download chain and instrument calibration are unverified.",
        "Existing prototype QC excludes 72.000 m placeholders and values outside 70–80 m, checks 1 m deviations from recent preceding readings and removes the tail of constant runs exceeding six hours. These rules can discard genuine extremes or quiet conditions. Rules were developed with knowledge of this archive.",
        "Rainfall uses the two local CWC archives. Only unique, finite nonnegative measurements at matching timestamps qualify. Availability at historical issue time cannot be independently reconstructed."]
    archives = sorted((ROOT/"outputs/live").glob("upper_anicut_live_2026*.csv"))
    if archives:
        with archives[-1].open(encoding="utf-8-sig") as stream:
            timestamps = sorted({r["timestamp"] for r in csv.DictReader(stream)
                                 if r["station_id"]==SITE and r["source_type"]=="live"})
        if timestamps:
            lines += ["",f"Reserved NWDP snapshot {archives[-1].name} contains {len(timestamps)} distinct station timestamps spanning {timestamps[0]} to {timestamps[-1]}. Snapshot files overlap, so counts are not summed. This availability check uses no 2026 labels for training, selection, interval fitting or scoring."]
    (ROOT/"DATA_QUALITY_REPORT.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    print(lines[3:6],flush=True)
    return accepted,levels,bounds,original,station["rows_read"]


def windows(accepted,levels,bounds,gauges,w):
    parts = rf.f.sample_parts(accepted,w,bounds)
    x,y,t = rf.arrays(sum(parts.values(),[]),levels,gauges)
    masks = {}
    for key,(a,b) in bounds.items():
        m = (t>=a)&(t<=b)
        assert all(s["start"]>=a and s["origin"]-s["start"]==(w-1)*H for s in parts[key])
        y[m] = rf.targets(y[m],t[m],b)
        masks[key] = m
    calendar = t[masks["train"]]
    inner = calendar[int(len(calendar)*.85)-1]
    train = t<inner
    stop = (t>=inner+w*H)&masks["train"]
    y[train] = rf.targets(y[train],t[train],inner)
    assert max(t[train])<inner<min(t[stop])
    return x,y,t,train,stop,masks,inner


def candidate(batch,size,drop,lr,weights):
    x,y,t,fit,stop,_,_ = batch
    torch.manual_seed(42)
    net = nn.Module()
    net.add_module("cell",nn.LSTM(9,size,batch_first=True))
    net.add_module("head",nn.Sequential(nn.Dropout(drop),nn.Linear(size,5)))
    opt = torch.optim.AdamW(net.parameters(),lr=lr)
    mean = x[fit].mean((0,1))
    scale = x[fit].std((0,1)).clip(.001)
    z = torch.tensor(((x-mean)/scale).clip(-10,10),dtype=torch.float32)
    def forward(i):
        return net.head(net.cell(z[i])[0][:,-1])
    def loss(i):
        a = torch.tensor(y[i]*100,dtype=torch.float32)
        valid = a.isfinite()
        weight = torch.tensor(weights).expand_as(a)[valid]
        return (nn.functional.smooth_l1_loss(forward(i)[valid],a[valid],reduction="none")*weight).sum()/weight.sum()
    best,history = math.inf,[]
    for epoch in range(30):
        net.train()
        total = 0
        for i in np.array_split(np.where(fit)[0],int(fit.sum()//128)+1):
            opt.zero_grad()
            v = loss(i)
            v.backward()
            nn.utils.clip_grad_norm_(net.parameters(),1)
            opt.step()
            total += v.item()*len(i)
        net.eval()
        with torch.inference_mode():
            val = loss(stop).item()
        history.append([total/int(fit.sum()),val])
        if val<best:
            best,at = val,epoch
            state = {k:v.clone() for k,v in net.state_dict().items()}
        elif epoch-at>=5:
            break
    net.load_state_dict(state)
    name = f"candidate_{x.shape[1]}_{size}"
    torch.save(dict(state_dict=state,mean=mean.tolist(),scale=scale.tolist(),window=x.shape[1],
                    hours=HOURS,hidden=size,dropout=drop,lr=lr,weights=weights,epoch=at+1),ART/(name+".pt"))
    def predict(mask):
        with torch.inference_mode():
            return forward(mask).numpy().astype(float)/100
    return name,predict,history


def mae(y,p):
    vals = [float(np.abs(a[np.isfinite(a)]-b[np.isfinite(a)]).mean()) if np.isfinite(a).any() else None
            for a,b in zip(y.T,p.T)]
    return vals


def prepare():
    torch.set_num_threads(2)
    ART.mkdir(exist_ok=True,parents=True)
    accepted,levels,bounds,original,n = dataset()
    model = GaugeModel()
    batch = windows(accepted,levels,bounds,model.rain,12)
    x,y,t,fit,stop,m,inner = batch
    np.testing.assert_allclose(x[fit].mean((0,1)),model.mean,rtol=1e-10)
    np.testing.assert_allclose(x[fit].std((0,1)).clip(.001),model.scale,rtol=1e-10)
    z = torch.tensor(((x-model.mean)/model.scale).clip(-10,10),dtype=torch.float32)
    def frozen(mask):
        with torch.inference_mode():
            return model.net(z[mask]).numpy().astype(float)/100
    # Hyperparameter selection on early validation. Later validation calibrates intervals.
    cut = t[m["validation"]][int(.55*m["validation"].sum())]
    def selection(b):
        xx,yy,tt,_,_,mm,_ = b
        sel = mm["validation"]&(tt<cut)
        return sel,rf.targets(yy[sel],tt[sel],cut-H)
    sel,truth = selection(batch)
    trials = []
    options = []
    for w in (12,24,48):
        b = batch if w==12 else windows(accepted,levels,bounds,model.rain,w)
        choose,target = selection(b)
        for size,drop,lr,weights in [(8,.1,.002,[1]*5),(20,.25,.001,[1,1,1,2,2])]:
            name,predict,history = candidate(b,size,drop,lr,weights)
            errors = mae(target,predict(choose))
            coverage = int(choose.sum())/int(sel.sum())
            eligible = coverage==1 and None not in errors
            trials.append(dict(name=name,windows=int(choose.sum()),errors=errors,eligible=eligible,history=history))
            print(name,errors,coverage,flush=True)
            if eligible:
                options.append((np.mean(errors),name,predict))
    assert options
    _,winner,new = min(options,key=lambda v:v[0])
    print("Selected",winner,flush=True)
    return dict(batch=batch,model=model,levels=levels,bounds=bounds,n=n,original=original,
                cut=cut,inner=inner,trials=trials,winner=winner,new=new,frozen=frozen,
                selection_mae=mae(truth,frozen(sel)))

def intervals(errors):
    # Symmetric 90% empirical interval; do not invent a quantile with too few scores.
    errors = sorted(abs(e) for e in errors if math.isfinite(e))
    rank = math.ceil(.9*(len(errors)+1))
    return errors[rank-1] if rank<=len(errors) else None


def direction(delta):
    return np.where(np.abs(delta)<.0005,0,np.sign(delta))


def metrics(origin,actual,pred,radius):
    err = pred-actual
    denom = float(((actual-actual.mean())**2).sum())
    ref = np.abs(actual-origin).mean()
    loss = np.abs(err).mean()
    out = dict(n=len(err),mae_m=float(loss),rmse_m=float(np.sqrt(np.mean(err**2))),
               bias_m=float(err.mean()),r2=1-float((err**2).sum())/denom if denom else None,
               direction_pct=float(100*np.mean(direction(pred-origin)==direction(actual-origin))),
               coverage_pct=float(100*np.mean(np.abs(err)<=radius)) if radius is not None else None,
               width_m=2*radius if radius is not None else None,
               mae_skill_pct=float(100*(1-loss/ref)) if ref else None)
    for col in ("mae","rmse","bias","width"):
        v = out[col+"_m"]
        out[col+"_cm"] = v*100 if v is not None else None
    return out


def crossings(origin,actual,pred,threshold):
    at_risk = origin<threshold
    obs,forecast = actual[at_risk]>=threshold,pred[at_risk]>=threshold
    tp,fp,fn,tn = [int(m.sum()) for m in (obs&forecast,~obs&forecast,obs&~forecast,~obs&~forecast)]
    return dict(hits=tp,false_alarms=fp,missed=fn,true_negatives=tn,
                precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None,
                false_alarm_rate=fp/(fp+tn) if fp+tn else None)


def evaluate(p):
    x,y,t,_,_,m,_ = p["batch"]
    cut = p["cut"]
    cal = m["validation"]&(t>=cut+11*H)
    test = m["test"]
    high = p["original"]["high_training_p90_m"]
    assert math.isclose(high,np.quantile([v for k,v in p["levels"].items() if k<=p["bounds"]["train"][1]],.9))
    reports,rows,events,plot = [],[],[],{}
    allmask = cal|test
    base = x[allmask,-1,0]
    recent = x[allmask,-6:,0]
    u = np.arange(6)-2.5
    slope = ((recent-recent.mean(1)[:,None])@u)/(u@u)
    estimates = {"Persistence":np.zeros((len(base),5)),
                 "Moving average":np.repeat((recent.mean(1)-base)[:,None],5,1),
                 "Linear trend":slope[:,None]*np.array(HOURS),
                 "LSTM":p["frozen"](allmask),"Candidate":p["new"](allmask)}
    delta = x[allmask,-1,1]
    truth = y[allmask]
    times = t[allmask]
    # Exercise the production adapter on genuine inputs at several separated origins.
    for i in np.where(test[allmask])[0][::25]:
        window = [dict(timestamp=(times[i]-k*H).isoformat(),river_level_m=p["levels"][times[i]-k*H],
                       source_type="CWC") for k in reversed(range(12))]
        live = p["model"].predict(window)
        np.testing.assert_allclose(live["raw_cm"],estimates["LSTM"][i]*100,atol=1e-4)
    for j,h in enumerate(HOURS):
        good = np.isfinite(truth[:,j])
        valid = test[allmask]&good
        calibration = cal[allmask]&good
        assert valid.any()
        series = []
        for i in np.where(valid)[0]:
            assert all(times[i]+k*H in p["levels"] for k in range(-11,h+1))
            assert times[i]+h*H<=p["bounds"]["test"][1]
            series.append(dict(time=(times[i]+h*H).isoformat(),actual=float(base[i]+truth[i,j]),
                               persistence=float(base[i]),lstm=float(base[i]+estimates["LSTM"][i,j])))
        plot[str(h)] = series
        for name,pred in estimates.items():
            radius = intervals((pred-truth)[calibration,j])
            actual = base+truth[:,j]
            forecast = base+pred[:,j]
            for i in np.where(valid)[0]:
                rows.append(dict(model=name,hours=h,origin=times[i].isoformat(),target=(times[i]+h*H).isoformat(),
                    origin_m=base[i],actual_m=actual[i],prediction_m=forecast[i],error_m=forecast[i]-actual[i],
                    error_cm=(forecast[i]-actual[i])*100,lower_m=forecast[i]-radius if radius is not None else None,
                    upper_m=forecast[i]+radius if radius is not None else None,previous_change_m=delta[i],
                    high=bool(base[i]>=high)))
            for regime,mask in {"All":valid,"Stable":abs(delta)<.0005,"Rising":delta>=.0005,
                                "Falling":delta<=-.0005,"Rapid rise":delta>=.05-1e-10,
                                "High":base>=high,"Realized rise":truth[:,j]>=.0005,
                                "Crossing 75m":(base<75)&(actual>=75)}.items():
                use = valid&mask
                if use.any():
                    reports.append(dict(model=name,hours=h,regime=regime,calibration_n=int(calibration.sum()),
                                        **metrics(base[use],actual[use],forecast[use],radius)))
            for threshold in (75.,75.6):
                events.append(dict(model=name,hours=h,threshold_m=threshold,
                    **crossings(base[valid],actual[valid],forecast[valid],threshold)))
    overall = [r for r in reports if r["regime"]=="All"]
    write_csv("LSTM_METRICS.csv",reports)
    write_csv("MODEL_COMPARISON.csv",overall)
    write_csv("LSTM_PREDICTIONS.csv",rows)
    write_csv("LSTM_CROSSINGS.csv",events)
    view = dict(rows=p["n"],accepted=len(p["levels"]),series=plot,metrics=reports,
                loss=p["original"]["windows"]["12"]["LSTM"]["history"],
                winner=p["winner"],digest=p["model"].digest,events=events)
    (ROOT/"frontend/src/validation.json").write_text(json.dumps(view,allow_nan=False),encoding="utf8")
    (ART/"selection.json").write_text(json.dumps(p["trials"],indent=2),encoding="utf8")
    return view


def validation_report(p,d):
    cp = torch.load(CHECKPOINT,map_location="cpu",weights_only=True)
    _,_,t,fit,stop,_,_ = p["batch"]
    def dates(a,b):
        return f"{a:%Y-%m-%d %H:%M} to {b:%Y-%m-%d %H:%M}"
    lines = ["# Upper Anicut · direct residual LSTM validation","",
        "Keep the deployed checkpoint. The new candidate's small average gain is insufficient evidence for replacement. Directional reliability, high-water behavior and interval calibration remain concerns.",
        "", "## Evidence and chronology", "",
        f"{d['accepted']:,} accepted readings from {d['rows']:,} Upper Anicut station rows. See [data quality](DATA_QUALITY_REPORT.md). All times IST.",
        *[f"- {name.capitalize()} — {dates(a,b)}" for name,(a,b) in p['bounds'].items()],
        "",f"Training fit origins ({fit.sum()}) — {dates(min(t[fit]),max(t[fit]))}. Internal early stopping origins ({stop.sum()}) — {dates(min(t[stop]),max(t[stop]))}. Fitted targets stop at {p['inner'].isoformat()}.",
        f"Candidate selection used the first 55% of validation origins with targets before {p['cut'].isoformat()}. Calibration windows begin no earlier than this boundary. Test results are retrospective because the project previously inspected this period. The 2026 NWDP archive remains unscored here. A separate station and datum audit is needed before any prospective use.",
        "Chronological partitions use 70/15/15% of accepted observations. The model stays fixed as the origin advances. Each sample requires 12 consecutive measurements through the origin and uninterrupted observations through its target. Inputs and targets stay inside their partition. This complete-case design favors better observed periods. Later origins can use newly observed levels. Overlapping outcomes are dependent.",
        "", "## Model and preprocessing","",
        f"Checkpoint `outputs/river_lstm/rolling_final/LSTM_12.pt` · SHA-256 `{d['digest']}`.",
        "The production model in src/gauge_inference.py calls the same features function as src/rolling_forecast.py. The first five channels come from measured river levels. Each row at time t has these nine features in order.",
        "1. River level in metres.",
        "2. Change from the preceding level in metres, zero at the window start.",
        "3. Level minus the mean of up to six levels through t.",
        "4. Population standard deviation over those same levels.",
        "5. Change from the first level in this window.",
        "6. Natural log of one plus Upper Anicut rain in mm.",
        "7. Natural log of one plus Musiri rain in mm.",
        "8. Upper Anicut rain availability, one when measured.",
        "9. Musiri rain availability, one when measured.",
        "",
        "Missing rain uses zero in the transformed channel and zero in its mask. No forecast rainfall or subsequent river levels enter the features. Archived rainfall has measurement timestamps but no independently verified publication times. Synthetic inference masks both gauges. Newly acquired river observations without paired rainfall do the same. No synthetic data entered these scores.",
        "The saved per-channel means and population standard deviations reproduced from the fit windows alone (scale floor 0.001). Standardized values are clipped to ±10. Production predictions were checked against offline outputs every 25th test origin within 0.0001 cm. The historical archive uses additional stuck-run screening. The live provider has a separate eligibility check, so accepted observations can differ even though model transforms match.",
        f"One batch-first LSTM layer with 9 inputs and 12 hidden units. Last hidden output → dropout 0.15 → linear layer with five direct centimetre changes. Shape [1,12,9] → [1,5]. Add each residual divided by 100 to the final level. No recursive feedback. Evaluation disables dropout and gradients.",
        f"Original training used AdamW, learning rate 0.003, weight decay 0.01, gradient norm limit 1, masked smooth L1 loss, seed 42, up to 24 epochs and patience 4. Epoch {cp['epoch']} selected. The dashboard uses the original saved loss history.",
        "", "## Matched test results", "",
        "Persistence holds the origin level. The moving average holds the last six-hour mean. Trend adds the six-hour least-squares slope times lead to the origin level. All five methods use exactly the same origins per lead. MAE gain = 100 × (1 − model MAE / persistence MAE). Bias and residuals use forecast minus actual. Direction compares the signs of changes from origin with a 0.5 mm deadband. R² uses test target variance. A negative score means the test mean would have smaller squared error.",
        "", "| Lead h | N | Days | MAE m | MAE cm | RMSE m | RMSE cm | R² | Bias cm | Persistence MAE cm | Gain % | Direction % | 90% coverage % | Width cm |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    def row(h,method="LSTM",regime="All"):
        return next(r for r in d["metrics"] if r["hours"]==h and r["model"]==method and r["regime"]==regime)
    for h in HOURS:
        a = row(h)
        days = len({s["time"][:10] for s in d["series"][str(h)]})
        lines.append(f"|{h}|{a['n']}|{days}|{a['mae_m']:.5f}|{a['mae_cm']:.3f}|{a['rmse_m']:.5f}|{a['rmse_cm']:.3f}|{a['r2']:.4f}|{a['bias_cm']:.3f}|{row(h,'Persistence')['mae_cm']:.3f}|{a['mae_skill_pct']:.2f}|{a['direction_pct']:.2f}|{a['coverage_pct']:.2f}|{a['width_cm']:.3f}|")
    lines += ["","Symmetric nominal 90% intervals use the absolute validation errors at rank ceil(0.90 × (n+1)) separately per method and lead. Calibration counts are "+", ".join(str(row(h)['calibration_n']) for h in HOURS)+". Coverage is far below 90%. Serial dependence and distribution shifts prevent coverage guarantees. These are offline diagnostics only.",
        "", "## Flood-related performance","",
        "Regimes use the preceding hourly change. Stable is below 0.5 mm magnitude, rising and falling use either sign outside that range, rapid rise starts at 5 cm/h. High water starts at the training 90th percentile (74.951 m). Realized rise groups by future target for scoring only. Regimes overlap. Empty strata have no scores.",
        "", "| Lead h | Rising N | LSTM MAE cm | Persistence MAE cm | Direction % | Rapid N | Rapid MAE cm | High N | High MAE cm |",
        "|---|---|---|---|---|---|---|---|---|"]
    for h in HOURS:
        a,b,c,e = [row(h,m,g) for m,g in (("LSTM","Rising"),("Persistence","Rising"),("LSTM","Rapid rise"),("LSTM","High"))]
        lines.append(f"|{h}|{a['n']}|{a['mae_cm']:.3f}|{b['mae_cm']:.3f}|{a['direction_pct']:.2f}|{c['n']}|{c['mae_cm']:.3f}|{e['n']}|{e['mae_cm']:.3f}|")
    lines += ["","The LSTM improves rising MAE through 12 h but slightly loses at 24 h. Rapid rises have very small samples. One-hour rapid-rise MAE exceeds persistence. High-water R² is negative at all five leads. The 24 h scores cover only seven target dates. These results do not establish reliable flood warning performance.",
        "An upward crossing requires an origin below the threshold and a target at or above it. This measures endpoint crossings per forecast, excluding interim peaks. No qualifying crossings occurred at the prototype 75 or 75.6 m thresholds. Recall is undefined and zero recorded misses provide no assurance. At 75 m the LSTM gave three false alarms at 1 h and one at 3 h. False alarm rate is FP/(FP+TN). Precision is undefined without predicted positives. See [crossings](LSTM_CROSSINGS.csv).",
        "", "## Candidate selection", "",
        "Six separately saved direct residual models retain the original lag, rate and rolling features. Each window uses its own fit-only scaling, internal stopping split, seed 42, AdamW, at most 30 epochs and patience 5. Eight hidden units use dropout 0.10, learning rate 0.002 and equal loss weights. Twenty units use 0.25, 0.001 and weights [1,1,1,2,2]. Bundled configurations cannot isolate the influence of each hyperparameter. Longer windows lose origins to gaps. Selection requires full validation origin coverage and five supported horizons, then minimizes equally weighted mean MAE.",
        "", "| Configuration | Selection origins | MAE cm at 1, 3, 6, 12, 24 h | Eligible |","|---|---|---|---|"]
    for trial in p["trials"]:
        errors = ", ".join("—" if v is None else f"{100*v:.3f}" for v in trial["errors"])
        lines.append(f"|{trial['name']}|{trial['windows']}|{errors}|{trial['eligible']}|")
    lines += ["",f"Selected challenger {d['winner']}. Original selection MAEs in cm were "+", ".join(f"{v*100:.3f}" for v in p["selection_mae"])+".",
        "Equal-lead mean test MAE in cm — "+", ".join(f"{method} {np.mean([row(h,method)['mae_cm'] for h in HOURS]):.4f}" for method in ("Persistence","Moving average","Linear trend","LSTM","Candidate"))+".",
        "The original wins 1 h MAE and 1, 12 and 24 h RMSE. The candidate wins MAE at the other leads by small amounts. No independent confirmation or statistical superiority claim. Recalibrate uncertainty and collect additional genuine rising events before considering replacement.",
        "", "## Reproduction", "",
        "Run `python -m src.lstm_validation` from the project root. Candidate artifacts and trial histories go to `outputs/river_lstm/validation_candidates`. The original checkpoint is read only. [Overall metrics](MODEL_COMPARISON.csv) · [Regime metrics](LSTM_METRICS.csv) · [Matched predictions](LSTM_PREDICTIONS.csv). Blank cells indicate unsupported quantities."]
    (ROOT/"LSTM_VALIDATION.md").write_text("\n".join(lines)+"\n",encoding="utf8")


if __name__=="__main__":
    study = prepare()
    validation_report(study,evaluate(study))
