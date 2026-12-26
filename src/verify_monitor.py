"""Independent replay of the current direct hourly forecast against SQLite."""
import json
import sqlite3
from datetime import datetime,timedelta
from pathlib import Path
import requests
import numpy as np
import torch
from src.rolling_forecast import OUT, Direct, features
from src.weather_level_data import IST


def run():
    doc=requests.get("http://127.0.0.1:5173/api/monitor",timeout=20).json()
    f=doc["primary"]
    assert f["checkpoint"]=="LSTM_12.pt" and f["executed"] and not f["fallback_reason"]
    assert f["source"]=="SIMULATED"
    origin=datetime.fromisoformat(f["origin"])
    sensor=datetime.fromisoformat(doc["observation"]["timestamp"])
    assert origin==sensor.astimezone(IST).replace(minute=0,second=0,microsecond=0)
    times=[(origin-timedelta(hours=i)).isoformat() for i in reversed(range(12))]
    assert times==f["timestamps"]
    db=sqlite3.connect("file:outputs/hybrid/exercise.sqlite?mode=ro",uri=True)
    inputs=[db.execute("SELECT level,source FROM readings WHERE time=?",(t,)).fetchone() for t in times]
    db.close()
    assert all(r and r[1].startswith("SIMULATED_") for r in inputs)
    levels=np.array([r[0] for r in inputs])
    assert levels.tolist()==f["inputs"]
    cp=torch.load(OUT/f["checkpoint"],map_location="cpu",weights_only=True)
    net=Direct(cp["kind"])
    net.load_state_dict(cp["state_dict"])
    net.eval()
    def predict(x):
        data=np.asarray(features(x,[[None]*12,[None]*12]))
        z=((data-cp["mean"])/cp["scale"]).clip(-10,10)
        tensor=torch.tensor(z[None],dtype=torch.float32)
        assert list(tensor.shape)==f["input_shape"]==[1,12,9]
        with torch.inference_mode():
            return net(tensor)[0].tolist()
    raw=predict(levels)
    assert np.allclose(raw,f["raw_cm"],atol=1e-6,rtol=0)
    for h,delta,row in zip(cp["hours"],raw,f["rows"],strict=True):
        assert row["hours"]==h and datetime.fromisoformat(row["time"])==origin+timedelta(hours=h)
        assert abs(row["level"]-(levels[-1]+delta/100))<1e-7
        assert row["persistence"]==levels[-1]
    alternate=levels-np.arange(11,-1,-1)*.01
    alternative=predict(alternate)
    assert not np.allclose(raw,alternative)
    return dict(status="INFERENCE_REPLAY_MATCHED",sensor=sensor.isoformat(),forecast=f,
                changed_history=alternate.tolist(),changed_output_cm=alternative)


if __name__=="__main__":
    proof=run()
    Path("INFERENCE.json").write_text(json.dumps(proof,indent=2),encoding="utf8")
    print(proof["status"],proof["forecast"]["id"])
