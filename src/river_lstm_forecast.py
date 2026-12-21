"""Measured CWC LSTM research, historical inference and guarded live forecasting.

All features are past measured levels. Recursive forecasts feed only model
output back to the input; actual future targets are used exclusively to score.
Training/validation/test boundaries are fixed in observation time before any
lookback selection. Complete windows must stay within their own partition.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config/river_lstm.json"
CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
MODEL_DIR = ROOT / CONFIG["output_dir"]
MODEL_PATH = MODEL_DIR / "upper_anicut_lstm.pt"
REPORT_PATH = MODEL_DIR / "evaluation.json"
HORIZONS = (1, 3, 6, 12, 24)
WINDOW = 24
MODEL_VERSION = "upper-anicut-lstm-v2"
MIN_SKILL = float(CONFIG["minimum_skill_vs_persistence"])
MIN_COVERAGE = float(CONFIG["minimum_test_interval_coverage"])
MIN_TEST_SAMPLES = int(CONFIG["minimum_test_pairs_for_publication"])
MIN_VALIDATION_SAMPLES = int(CONFIG["minimum_validation_pairs_for_publication"])
MIN_TRAIN_SAMPLES = int(CONFIG["minimum_training_samples"])


def _deps():
    import numpy as np
    import torch
    from sklearn.preprocessing import MinMaxScaler
    from torch import nn
    torch.set_num_threads(int(CONFIG.get("cpu_threads", 2)))
    return np, torch, MinMaxScaler, nn


def _network(nn, channels=1, outputs=1):
    class RiverLSTM(nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm1 = nn.LSTM(channels, 64, batch_first=True)
            self.dropout1 = nn.Dropout(.2)
            self.lstm2 = nn.LSTM(64, 32, batch_first=True)
            self.dropout2 = nn.Dropout(.2)
            self.dense = nn.Linear(32, 16)
            self.output = nn.Linear(16, outputs)

        def forward(self, x):
            x, _ = self.lstm1(x)
            x, _ = self.lstm2(self.dropout1(x))
            return self.output(nn.functional.relu(self.dense(self.dropout2(x[:, -1]))))
    return RiverLSTM()


def _readings(accepted, *, manual=False):
    """Reject simulated/mixed stations, nonfinite levels, and conflicting duplicates."""
    rows = {}
    conflicts = set()
    for o in accepted:
        if o.get("source_type") not in (("manual",) if manual else (None, "historical", "live")):
            raise ValueError("Only QC-accepted measured CWC/NWDP observations are allowed")
        if o.get("station_id", "UPPER_ANICUT") != "UPPER_ANICUT":
            raise ValueError("Only UPPER_ANICUT observations are allowed")
        t, v = o["observed_at"], float(o["river_level_m"])
        if t.tzinfo is None or not math.isfinite(v):
            raise ValueError("Measured observations must have aware timestamps and finite levels")
        if t in rows and rows[t] != v:
            conflicts.add(t)
        rows[t] = v
    return {t: rows[t] for t in sorted(rows) if t not in conflicts}


def continuous_samples(accepted, window=WINDOW):
    readings = _readings(accepted)
    times = list(readings)
    runs = []
    for t in times:
        if not runs or t - runs[-1][-1] != timedelta(hours=1):
            runs.append([t])
        else:
            runs[-1].append(t)
    samples = []
    for run in runs:
        for i in range(window, len(run)):
            samples.append({"origin": run[i-1], "start": run[i-window],
                            "window": [readings[t] for t in run[i-window:i]],
                            "target_time": run[i], "target": readings[run[i]]})
    intervals = [(b-a).total_seconds()/3600 for a,b in zip(times,times[1:])]
    digest = hashlib.sha256("\n".join(f"{t.isoformat()},{readings[t]:.9f}" for t in times).encode()).hexdigest()
    return samples, {"accepted_observations": len(times), "data_fingerprint": digest,
        "continuous_runs": len(runs), "hourly_samples": len(samples),
        "longest_continuous_run_hours": max(map(len,runs), default=0),
        "first_observation": times[0].isoformat() if times else None,
        "last_observation": times[-1].isoformat() if times else None,
        "gaps_over_one_hour": sum(h>1 for h in intervals),
        "long_gaps_over_3h": sum(h>3 for h in intervals),
        "maximum_observation_gap_hours": max(intervals, default=0),
        "timestamp_interval_hours": dict(Counter(f"{h:g}" for h in intervals))}


def partitions(accepted):
    times = sorted(_readings(accepted))
    if len(times) < 10:
        raise ValueError("Insufficient measured observations")
    a, b = int(len(times)*.70), int(len(times)*.85)
    return {"train": (times[0], times[a-1]), "validation": (times[a], times[b-1]), "test": (times[b], times[-1])}


def sample_parts(accepted, window, bounds):
    samples, _ = continuous_samples(accepted, window)
    return {name: [s for s in samples if start <= s["start"] and s["target_time"] <= end]
            for name,(start,end) in bounds.items()}


def _metric(pred, actual, base=None):
    if len(actual) == 0:
        return {"samples": 0, "mae_m": None, "rmse_m": None, "bias_m": None, "r2": None, "skill_vs_persistence": None}
    errors = [float(p-a) for p,a in zip(pred,actual)]
    mae = statistics.fmean(abs(e) for e in errors)
    mean = statistics.fmean(float(a) for a in actual)
    sst = sum((float(a)-mean)**2 for a in actual)
    out = {"samples": len(actual), "mae_m": mae, "rmse_m": math.sqrt(statistics.fmean(e*e for e in errors)),
           "bias_m": statistics.fmean(errors), "r2": 1-sum(e*e for e in errors)/sst if sst else None}
    if base is not None:
        bmae = statistics.fmean(abs(float(p-a)) for p,a in zip(base,actual))
        out["skill_vs_persistence"] = 1-mae/bmae if bmae else None
    return out


def _batch_predict(model, scaler, windows, target_mode, max_horizon, torch, np):
    if not len(windows):
        return np.empty((0,max_horizon))
    x = scaler.transform(np.asarray(windows).reshape(-1,1)).reshape(len(windows),-1,1)
    x = torch.tensor(x,dtype=torch.float32)
    predictions = []
    model.eval()
    with torch.inference_mode():
        for _ in range(max_horizon):
            z = model(x)
            if target_mode == "delta":
                z = x[:,-1,:] + z
            predictions.append(scaler.inverse_transform(z.numpy()).ravel())
            x = torch.cat((x[:,1:,:], z[:,None,:]),dim=1)
    return np.column_stack(predictions)


def _pairs(rows, readings, horizon, end):
    return [s for s in rows if s["origin"]+timedelta(hours=horizon) <= end
            and all(s["origin"]+timedelta(hours=k) in readings for k in range(1,horizon+1))]


def dataset_report(inputs):
    station = inputs["primary"]
    accepted, rejected, summary = inputs["qc"][station]
    _, info = continuous_samples(accepted)
    bounds = partitions(accepted)
    info.update({"station_id": station, "units": "metres", "source_file": str(inputs["raw"].relative_to(ROOT)),
        "timestamp_format": "DD-MM-YYYY HH:MM; +05:30 assumed by existing registry",
        "datum": "reduced_level (ASSUMED); zero gauge RL 72.6 m; provider confirmation pending",
        "rejected_observations": len(rejected), "rejected_by_reason": dict(Counter(o.get("qc_code") for o in rejected)),
        "loader_counts": inputs["loaded"][station]["counts"], "qc": summary,
        "suspicious_values_review": "Existing QC treats 72.000 m as a suspected fill value: repeated 4,059 times with runs up to 1,084 hours in prior inspection. >1000 m exceeds station RL/range and is rejected as out of range. These are documented prototype QC assumptions, not authoritative provider flags; raw observations remain preserved.",
        "sequence_counts": {str(w): {**{k:len(v) for k,v in sample_parts(accepted,w,bounds).items()},
                                    "all_continuous":continuous_samples(accepted,w)[1]["hourly_samples"]} for w in (6,12,24,48)},
        "split": {k:[a.isoformat(),b.isoformat()] for k,(a,b) in bounds.items()},
        "weather_features": "Univariate pipeline excludes rain. See river_multivariate for timestamp-aligned CWC rain and Musiri research.",
        "raw_data_preserved": True})
    return info


def _save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value,indent=2,allow_nan=False),encoding="utf-8")


def train(accepted, station_id="UPPER_ANICUT", *, epochs=None, patience=None):
    np,torch,Scaler,nn = _deps()
    if station_id != "UPPER_ANICUT":
        raise ValueError("CWC LSTM is restricted to UPPER_ANICUT")
    readings = _readings(accepted)
    _, info = continuous_samples(accepted)
    bounds = partitions(accepted)
    epochs = epochs or int(CONFIG.get("epochs",100))
    patience = patience or int(CONFIG.get("early_stopping_patience",15))
    candidates = []
    for window in CONFIG.get("lookback_windows",[6,12,24,48]):
        parts = sample_parts(accepted,window,bounds)
        if min(map(len,parts.values())) < 1:
            continue
        tr,va = parts["train"],parts["validation"]
        scaler = Scaler().fit(np.array([v for t,v in readings.items() if bounds["train"][0]<=t<=bounds["train"][1]]).reshape(-1,1))
        def xy(rows, mode):
            x = scaler.transform(np.asarray([s["window"] for s in rows]).reshape(-1,1)).reshape(-1,window,1)
            y = scaler.transform(np.asarray([s["target"] for s in rows]).reshape(-1,1))
            if mode == "delta":
                y = y-x[:,-1,:]
            return torch.tensor(x,dtype=torch.float32),torch.tensor(y,dtype=torch.float32)
        for mode in ("level","delta"):
            torch.manual_seed(int(CONFIG.get("seed",42)))
            model = _network(nn)
            opt = torch.optim.Adam(model.parameters(),lr=float(CONFIG.get("learning_rate",.001)))
            loss_fn = nn.MSELoss()
            xtr,ytr = xy(tr,mode); xv,yv = xy(va,mode)
            best, stale, history = float("inf"),0,[]
            name = f"lstm_{window}h_{mode}"
            path = MODEL_DIR/"research"/(name+".pt")
            for epoch in range(epochs):
                model.train()
                total = 0.0
                # Preserve chronological batch order, including across epochs.
                for i in range(0,len(xtr),256):
                    opt.zero_grad()
                    loss = loss_fn(model(xtr[i:i+256]),ytr[i:i+256])
                    loss.backward(); opt.step()
                    total += float(loss.detach())*len(xtr[i:i+256])
                model.eval()
                with torch.inference_mode():
                    p = model(xv); vl=float(loss_fn(p,yv)); mae=float(torch.mean(abs(p-yv)))/float(scaler.scale_[0])
                history.append({"epoch":epoch+1,"loss":total/len(xtr),"val_loss":vl,"val_mae_m":mae})
                if vl < best:
                    best,stale = vl,0
                    cp = {"state_dict":model.state_dict(),"scaler_min":float(scaler.data_min_[0]),"scaler_max":float(scaler.data_max_[0]),
                        "station_id":station_id,"window":window,"target_mode":mode,"data_fingerprint":info["data_fingerprint"],
                        "model_version":MODEL_VERSION,"features":["past_measured_level_m"],"split":{k:[a.isoformat(),b.isoformat()] for k,(a,b) in bounds.items()}}
                    path.parent.mkdir(parents=True,exist_ok=True); torch.save(cp,path)
                else:
                    stale += 1
                    if stale>=patience: break
            cp = torch.load(path,map_location="cpu",weights_only=True); model.load_state_dict(cp["state_dict"])
            predictions = _batch_predict(model,scaler,[s["window"] for s in va],mode,max(HORIZONS),torch,np)
            by_origin = {s["origin"]:p for s,p in zip(va,predictions)}
            scores = {}
            for h in HORIZONS:
                pairs = _pairs(va,readings,h,bounds["validation"][1])
                scores[str(h)] = _metric([by_origin[s["origin"]][h-1] for s in pairs],
                    [readings[s["origin"]+timedelta(hours=h)] for s in pairs], [s["window"][-1] for s in pairs])
            score = statistics.fmean(m["mae_m"] for m in scores.values() if m["samples"])
            candidate = {"name":name,"window":window,"target_mode":mode,"validation_mean_horizon_mae_m":score,
                         "validation":scores,"history":history,"sample_counts":{k:len(v) for k,v in parts.items()}}
            candidates.append(candidate)
            _save_json(path.with_suffix(".json"),candidate)
            print(f"{name}: {len(history)} epochs; validation mean MAE {score:.5f} m",flush=True)
    if not candidates:
        raise ValueError("No continuous measured sequences available in all partitions")
    eligible = [c for c in candidates if all(m["samples"] >= MIN_VALIDATION_SAMPLES for m in c["validation"].values())]
    chosen = min(eligible or candidates,key=lambda c:c["validation_mean_horizon_mae_m"])
    cp = torch.load(MODEL_DIR/"research"/(chosen["name"]+".pt"),map_location="cpu",weights_only=True)
    torch.save(cp,MODEL_PATH)
    _save_json(MODEL_DIR/"scaler.json",{"data_min_m":cp["scaler_min"],"data_max_m":cp["scaler_max"],"fit_partition":"train"})
    _save_json(MODEL_DIR/"model_metadata.json",{k:v for k,v in cp.items() if k!="state_dict"})
    _save_json(MODEL_DIR/"training_history.json",chosen["history"])
    _save_json(MODEL_DIR/"validation_candidates.json",candidates)
    report = evaluate_checkpoint(accepted,cp,chosen,candidates)
    _save_json(REPORT_PATH,public(report))
    return report


def _load_checkpoint(cp):
    np,torch,Scaler,nn = _deps()
    model = _network(nn); model.load_state_dict(cp["state_dict"]); model.eval()
    scaler = Scaler().fit(np.array([[cp["scaler_min"]],[cp["scaler_max"]]]))
    return model,scaler,np,torch


def evaluate_checkpoint(accepted,cp,chosen,candidates):
    """Test only the validation-selected LSTM. Baselines are never deployment fallbacks."""
    from sklearn.linear_model import Ridge
    model,scaler,np,torch = _load_checkpoint(cp)
    readings = _readings(accepted); bounds=partitions(accepted)
    parts=sample_parts(accepted,cp["window"],bounds)
    _,info=continuous_samples(accepted,cp["window"])
    arrays={name: _batch_predict(model,scaler,[s["window"] for s in rows],cp["target_mode"],max(HORIZONS),torch,np)
            for name,rows in parts.items() if name!="train"}
    maps={name:{s["origin"]:p for s,p in zip(parts[name],values)} for name,values in arrays.items()}
    horizons=[]; all_records=[]
    def features(rows):
        x=np.asarray([s["window"] for s in rows]); last=x[:,-1:]
        # Relative changes: invariant to absolute gauge level, fitted only on train.
        return np.column_stack((x-last,np.mean(x,axis=1)-last.ravel(),np.std(x,axis=1)))
    for h in HORIZONS:
        pair_parts={name:_pairs(rows,readings,h,bounds[name][1]) for name,rows in parts.items()}
        models={name:{} for name in ("lstm","persistence","moving_average","ridge_ar")}
        train_rows=pair_parts["train"]; val_rows=pair_parts["validation"]
        ridge=None
        if train_rows and val_rows:
            xtr=features(train_rows); ytr=np.array([readings[s["origin"]+timedelta(hours=h)]-s["window"][-1] for s in train_rows])
            vx=features(val_rows); vy=np.array([readings[s["origin"]+timedelta(hours=h)] for s in val_rows]); latest=np.array([s["window"][-1] for s in val_rows])
            fits=[Ridge(alpha=alpha).fit(xtr,ytr) for alpha in (.01,.1,1,10,100)]
            ridge=min(fits,key=lambda m:float(np.mean(abs(m.predict(vx)+latest-vy))))
        predictions={}
        for part in ("validation","test"):
            rows=pair_parts[part]; actual=[readings[s["origin"]+timedelta(hours=h)] for s in rows]
            base=[s["window"][-1] for s in rows]
            preds={"lstm":[maps[part][s["origin"]][h-1] for s in rows],"persistence":base,
                   "moving_average":[statistics.fmean(s["window"][-6:]) for s in rows]}
            preds["ridge_ar"]=list(ridge.predict(features(rows))+np.asarray(base)) if rows and ridge is not None else base
            predictions[part]=(rows,actual,preds)
            for name,pred in preds.items():
                models[name][part]=_metric(pred,actual,base)
                rising=[i for i,s in enumerate(rows) if s["window"][-1]>s["window"][-2]]
                models[name][part+"_rising"]=_metric([pred[i] for i in rising],[actual[i] for i in rising],[base[i] for i in rising])
        vrows,vactual,vpred=predictions["validation"]; trows,tactual,tpred=predictions["test"]
        interval={}
        for name in models:
            residuals=[a-p for a,p in zip(vactual,vpred[name])]
            if residuals and tactual:
                lo,hi=map(float,np.quantile(residuals,[.05,.95]))
                coverage=sum(p+lo<=a<=p+hi for a,p in zip(tactual,tpred[name]))/len(tactual)
                models[name]["interval"]={"low_offset_m":lo,"high_offset_m":hi,"test_coverage":coverage,"method":"validation residual 5th/95th percentiles"}
        interval=models["lstm"].get("interval",{})
        problems=[]
        if len(train_rows)<MIN_TRAIN_SAMPLES or len(vrows)<MIN_VALIDATION_SAMPLES or len(trows)<MIN_TEST_SAMPLES:
            problems.append(f"Insufficient samples: train={len(train_rows)}, validation={len(vrows)}, test={len(trows)}; require {MIN_TRAIN_SAMPLES}/{MIN_VALIDATION_SAMPLES}/{MIN_TEST_SAMPLES}")
        for part in ("validation","test"):
            skill=models["lstm"][part].get("skill_vs_persistence")
            if skill is None or skill<MIN_SKILL:
                problems.append(f"{part} skill {skill} is below {MIN_SKILL:.0%}")
        if interval.get("test_coverage",0)<MIN_COVERAGE:
            problems.append(f"Test interval coverage {interval.get('test_coverage')} is below {MIN_COVERAGE:.0%}")
        split={"samples":{k:len(v) for k,v in pair_parts.items()},"periods":{k:[a.isoformat(),b.isoformat()] for k,(a,b) in bounds.items()},"fractions":[.70,.15,.15],"method":"chronological observations; windows wholly inside each partition"}
        horizons.append({"horizon_hours":h,"selected_model":"lstm","published":not problems,
            "validation_status":"PUBLISHED" if not problems else "INSUFFICIENT_DATA" if any(p.startswith("Insufficient") for p in problems) else "FAILED_VALIDATION",
            "reason":"; ".join(problems) if problems else "Passed all configured publication checks", "models":models,"split":split,"interval":interval})
        for s,a,p,b in zip(trows,tactual,tpred["lstm"],tpred["persistence"]):
            all_records.append({"origin":s["origin"].isoformat(),"time":(s["origin"]+timedelta(hours=h)).isoformat(),
                "horizon_hours":h,"actual_m":float(a),"predicted_m":float(p),"persistence_m":float(b),"error_m":float(p-a),
                "lower_m":float(p+interval.get("low_offset_m",0)),"upper_m":float(p+interval.get("high_offset_m",0))})
    with (MODEL_DIR/"actual_vs_predicted.csv").open("w",newline="",encoding="utf-8") as handle:
        writer=csv.DictWriter(handle,fieldnames=list(all_records[0]) if all_records else ["origin","time","horizon_hours","actual_m","predicted_m"])
        writer.writeheader();writer.writerows(all_records)
    report={"station_id":"UPPER_ANICUT","label":"MODEL PREDICTION","model_version":MODEL_VERSION,"window_hours":cp["window"],
        "target_mode":cp["target_mode"],"selection":"Prefer full validation support then lowest mean validation MAE across horizons; test not used for selection",
        "models_compared":["lstm","persistence","moving_average","ridge_ar"],"data":{**info,"accepted_readings":info["accepted_observations"],
        "first":info["first_observation"],"last":info["last_observation"],"continuous_hourly_samples":info["hourly_samples"],"basis":"QC-accepted historical CWC measurements; no interpolation"},
        "horizons":horizons,"test_series":[r for r in all_records if r["horizon_hours"]==1],"historical_predictions":all_records,
        "eligible_origins":[s["origin"].isoformat() for s in _pairs(parts["test"],readings,24,bounds["test"][1])],"training":{"history":chosen["history"],"candidates":[{k:v for k,v in c.items() if k!="history"} for c in candidates]},
        "publishing_rule":f"LSTM: >= {MIN_SKILL:.0%} skill on validation and test, >= {MIN_COVERAGE:.0%} interval coverage, >= {MIN_TRAIN_SAMPLES}/{MIN_VALIDATION_SAMPLES}/{MIN_TEST_SAMPLES} train/validation/test pairs",
        "affects_risk_assessment":False,"affects_disaster_state":False,"authorizes_actions":False}
    return {**report,"_model":model,"_scaler":scaler,"_checkpoint":cp}


def evaluate(accepted,station_id="UPPER_ANICUT"):
    _,info=continuous_samples(accepted)
    base={"station_id":station_id,"label":"MODEL PREDICTION","model_version":MODEL_VERSION,"models_compared":["lstm","persistence"],
        "data":{**info,"accepted_readings":info["accepted_observations"]},"test_series":[],"historical_predictions":[],"eligible_origins":[],
        "affects_risk_assessment":False,"affects_disaster_state":False,"authorizes_actions":False}
    reason="LSTM evaluation artifact unavailable; run training."
    if MODEL_PATH.exists() and REPORT_PATH.exists():
        _,torch,_,_=_deps(); cp=torch.load(MODEL_PATH,map_location="cpu",weights_only=True)
        report=json.loads(REPORT_PATH.read_text(encoding="utf-8"))
        if (cp.get("data_fingerprint")==info["data_fingerprint"]==report["data"].get("data_fingerprint")
                and cp.get("station_id")==station_id and cp.get("model_version")==MODEL_VERSION):
            model,scaler,_,_=_load_checkpoint(cp)
            return {**report,"_model":model,"_scaler":scaler,"_checkpoint":cp}
        reason="CWC observations or model version changed; retrain to validate this artifact."
    return {**base,"horizons":[{"horizon_hours":h,"selected_model":"lstm","published":False,"models":{},"validation_status":"INSUFFICIENT_DATA","reason":reason} for h in HORIZONS]}


def historical_forecast(evaluation,accepted,origin_text):
    if evaluation.get("_model") is None:
        raise ValueError("Train and evaluate the CWC LSTM before historical inference")
    origin=datetime.fromisoformat(origin_text.replace("Z","+00:00"))
    if origin.tzinfo is None:
        raise ValueError("Historical origin must include its timezone")
    eligible={datetime.fromisoformat(t) for t in evaluation.get("eligible_origins",[])}
    if origin not in eligible:
        raise ValueError("Choose an eligible origin in the independent test period")
    cp=evaluation["_checkpoint"]; readings=_readings(accepted)
    times=[origin-timedelta(hours=k) for k in range(cp["window"]-1,-1,-1)]
    if not all(t in readings for t in times):
        raise ValueError("Historical window is incomplete")
    np,torch,_,_=_deps()
    pred=_batch_predict(evaluation["_model"],evaluation["_scaler"],[[readings[t] for t in times]],cp["target_mode"],max(HORIZONS),torch,np)[0]
    rows=[]
    for h in evaluation["horizons"]:
        n=h["horizon_hours"]; target=origin+timedelta(hours=n); interval=h.get("interval",{})
        # Targets outside test partition or missing are explicitly unavailable.
        test_end=datetime.fromisoformat(cp["split"]["test"][1])
        actual=readings.get(target) if target<=test_end else None
        value=float(pred[n-1]); change=value-readings[origin]
        rows.append({"horizon_hours":n,"origin":origin.isoformat(),"time":target.isoformat(),"actual_m":actual,
            "predicted_m":value,"error_m":value-actual if actual is not None else None,
            "expected_change_m":change,"trend":"RISING" if change>.001 else "FALLING" if change<-.001 else "STABLE",
            "lower_m":value+interval.get("low_offset_m",0),"upper_m":value+interval.get("high_offset_m",0),
            "validation_status":h["validation_status"],"model_name":"UpperAnicutLSTM","model_version":MODEL_VERSION,
            "data_source":"HISTORICAL CWC DATA","data_quality_status":"QC_ACCEPTED","scope":"HISTORICAL_RESEARCH"})
    return {"title":"Historical Forecast Evaluation","origin":origin.isoformat(),"scope":"HISTORICAL_RESEARCH",
        "observations":[{"time":t.isoformat(),"level_m":readings[t]} for t in times],"predictions":rows,
        "last_observed_level_m":readings[origin],"affects_live_state":False,"authorizes_actions":False}


def forecast_now(evaluation,accepted,now,max_input_age_hours=3.0, *, manual=False):
    readings=_readings(accepted,manual=manual); latest=max(readings,default=None)
    age=(now-latest).total_seconds()/3600 if latest else None
    cp=evaluation.get("_checkpoint",{}); window=int(cp.get("window",WINDOW))
    times=[latest-timedelta(hours=k) for k in range(window-1,-1,-1)] if latest else []
    complete=len(times)==window and all(t in readings for t in times)
    fresh=age is not None and 0<=age<=max_input_age_hours
    values=None
    if fresh and complete and evaluation.get("_model") is not None and any(h["published"] for h in evaluation["horizons"]):
        np,torch,_,_=_deps()
        values=_batch_predict(evaluation["_model"],evaluation["_scaler"],[[readings[t] for t in times]],cp["target_mode"],max(HORIZONS),torch,np)[0]
    result=[]
    for h in evaluation["horizons"]:
        n=h["horizon_hours"]
        row={"horizon_hours":n,"label":"MODEL PREDICTION","model":"lstm","model_name":"UpperAnicutLSTM","model_version":MODEL_VERSION,
            "published":h["published"],"predicted_level_m":None,"interval_m":None,"valid_for":None,"forecast_origin":None,
            "latest_observed_level_m":readings.get(latest),"input_latest_observed_at":latest.isoformat() if latest else None,
            "input_age_hours":round(age,2) if age is not None else None,"data_source":"MEASURED CWC/NWDP INPUT",
            "data_quality_status":"QC_ACCEPTED_FRESH" if fresh else "STALE_OR_UNAVAILABLE"}
        if not fresh:
            row.update(status="NO_FORECAST_INPUT_STALE",reason="Awaiting recent gauge observations")
        elif latest+timedelta(hours=n)<=now:
            row.update(status="TARGET_EXPIRED",reason="Forecast time already passed")
        elif not complete:
            row.update(status="NO_FORECAST_INPUT_INCOMPLETE",reason=f"Need {window} consecutive measured hourly observations")
        elif not h["published"] or values is None:
            row.update(status="NOT_PUBLISHED",reason=h["reason"])
        else:
            value=float(values[n-1]); interval=h["interval"]
            row.update(status="FORECAST",reason=None,predicted_level_m=value,interval_m=[value+interval["low_offset_m"],value+interval["high_offset_m"]],
                valid_for=(latest+timedelta(hours=n)).isoformat(),forecast_origin=latest.isoformat())
        result.append(row)
    return result


def public(evaluation):
    return {k:v for k,v in evaluation.items() if not k.startswith("_")}


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=("audit","train","evaluate","historical"))
    parser.add_argument("--origin")
    args=parser.parse_args(argv)
    from src.hydro_analysis import load_analysis_inputs
    inputs=load_analysis_inputs(); accepted=inputs["qc"][inputs["primary"]][0]
    if not inputs["loaded"][inputs["primary"]]["identity"]["verified"]:
        raise RuntimeError("CWC station identity verification failed")
    if args.command=="audit":
        result=dataset_report(inputs); _save_json(MODEL_DIR/"dataset_quality.json",result)
    elif args.command=="train":
        _save_json(MODEL_DIR/"dataset_quality.json",dataset_report(inputs))
        result=public(train(accepted,inputs["primary"]))
    elif args.command=="historical":
        evaluation=evaluate(accepted)
        origin=args.origin or next(iter(evaluation.get("eligible_origins",[])),None)
        if origin is None: raise ValueError("No eligible historical origins; train first")
        result=historical_forecast(evaluation,accepted,origin)
    else:
        result=public(evaluate(accepted))
    print(json.dumps(result,indent=2,allow_nan=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
