"""Recompute retrospective skill from frozen checkpoints without retraining."""
import json
from datetime import datetime, timedelta
import numpy as np
import torch
from src import river_lstm_forecast as gauge
from src.weather_level_data import ROOT, DATA, OUT, IST
from src.weather_level_model import H, FEATURES, WeatherLSTM, inputs, normalize, predict
from src.train_weather_level import digest, interval, targets
from src.hydro_analysis import load_analysis_inputs


def score(y, p, base, lower, upper, direction_origin=None):
    paired = np.isfinite(base)
    actual = np.sign(np.round(y[paired]-base[paired],3))
    direction = base if direction_origin is None else direction_origin
    predicted = np.sign(np.round(p[paired]-direction[paired],3))
    return dict(**gauge._metric(p,y), persistence_mae=float(np.mean(abs(y[paired]-base[paired]))),
                paired_mae=float(np.mean(abs(p[paired]-y[paired]))),paired_samples=int(paired.sum()),
                coverage=float(np.mean((lower<=y)&(upper>=y))),width_m=float(np.mean(upper-lower)),
                directional_accuracy=float(np.mean(actual==predicted)))


def run():
    data = load_analysis_inputs()
    assert data["loaded"]["UPPER_ANICUT"]["identity"]["verified"]
    obs = data["qc"]["UPPER_ANICUT"][0]
    readings = gauge._readings(obs)
    ev = gauge.evaluate(obs)
    cp = ev["_checkpoint"]
    assert cp["features"]==["past_measured_level_m"] and cp["target_mode"]=="delta"
    bounds = gauge.partitions(obs)
    assert cp["split"] == {k:[a.isoformat(),b.isoformat()] for k,(a,b) in bounds.items()}
    rows = gauge.sample_parts(obs,cp["window"],bounds)["test"]
    values = gauge._batch_predict(ev["_model"],ev["_scaler"],[r["window"] for r in rows],"delta",24,torch,np)
    results = {"gauge":{}, "weather":{}, "seasonal_medians":{}}
    for h in ev["horizons"]:
        n = h["horizon_hours"]
        pairs = gauge._pairs(rows,readings,n,bounds["test"][1])
        lookup = {r["origin"]:v[n-1] for r,v in zip(rows,values)}
        p = np.array([lookup[r["origin"]] for r in pairs],dtype=float)
        y = np.array([readings[r["origin"]+timedelta(hours=n)] for r in pairs])
        base = np.array([r["window"][-1] for r in pairs])
        band = h["interval"]
        m = score(y,p,base,p+band["low_offset_m"],p+band["high_offset_m"])
        assert abs(m["mae_m"]-h["models"]["lstm"]["test"]["mae_m"])<1e-5
        results["gauge"][n] = m
    report = json.loads((OUT/"metrics.json").read_text())
    path = OUT/"weather_direct.pt"
    assert digest(path)==report["checkpoint_sha256"]
    state = torch.load(path,map_location="cpu",weights_only=True)
    assert state["features"]==FEATURES and state["horizons"]==H
    def archive(site):
        files = [DATA/f"{site}_{year}.json" for year in range(2021,2026)]
        for f in files:
            assert digest(f)==report["sources"][f.name]
        return [json.loads(f.read_text()) for f in files]
    times,x = inputs(archive("upper_anicut"), archive("musiri"), datetime(2026,1,1,tzinfo=IST))
    y = targets(times,readings)
    keep = np.isfinite(y).any(axis=1)
    x,y = x[keep],y[keep]
    times = np.array(times)[keep]
    years = np.array([t.year for t in times])
    tr = years<=2023
    mean,scale = state["mean"].numpy(),state["scale"].numpy()
    assert np.allclose(mean,x[tr].mean((0,1))) and np.allclose(scale,x[tr].std((0,1)).clip(.001))
    assert np.isclose(state["center"],np.nanmean(y[tr])) and np.isclose(state["spread"],np.nanstd(y[tr]))
    model = WeatherLSTM()
    model.load_state_dict(state["state"])
    z = normalize(x,mean,scale)
    p = predict(model,z,state["center"],state["spread"]).astype(float)
    z[:,:,:-4]=0
    muted = predict(model,z,state["center"],state["spread"])
    for j,n in enumerate(H[1:],1):
        test = (years==2025)&np.isfinite(y[:,j])
        val = (years==2024)&np.isfinite(y[:,j])
        radius = interval(p[val,j]-y[val,j])
        assert np.isclose(radius,report["horizons"][j]["models"]["lstm"]["test"]["half_width_m"],atol=1e-5)
        actual,forecast = y[test,j],p[test,j]
        m = score(actual,forecast,y[test,0],forecast-radius,forecast+radius,p[test,0])
        months = np.array([(t+timedelta(hours=n)).month for t in times])
        med = np.array([np.nanmedian(y[tr & (months==i),j]) for i in range(1,13)])
        m["seasonal_mae"] = float(abs(med[months[test]-1]-actual).mean())
        m["muted_mae"] = float(abs(muted[test,j]-actual).mean())
        results["weather"][n] = m
    for month in range(1,13):
        v = [v for t,v in readings.items() if t.astimezone(IST).month==month]
        results["seasonal_medians"][month] = round(float(np.median(v)),3)
    return results


if __name__=="__main__":
    output = json.dumps(run(),indent=2,allow_nan=False)
    (ROOT/"BACKTEST.json").write_text(output+"\n")
    print(output)
