"""Inference adapter for the frozen rolling_final direct residual model."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

CHECKPOINT=Path(__file__).resolve().parents[1]/"outputs/river_lstm/rolling_final/LSTM_12.pt"
HOURS=(1,3,6,12,24)


class GaugeModel:
    def __init__(self,path=CHECKPOINT):
        import numpy as np
        import torch
        from src.rolling_forecast import Direct, features, rain
        cp=torch.load(path,map_location="cpu",weights_only=True)
        if cp["kind"]!="LSTM" or cp["window"]!=12 or tuple(cp["hours"])!=HOURS:
            raise ValueError("Incompatible gauge checkpoint")
        self.mean=np.asarray(cp["mean"])
        self.scale=np.asarray(cp["scale"])
        if (self.mean.shape!=(9,) or self.scale.shape!=(9,) or not np.isfinite(self.mean).all()
                or not np.isfinite(self.scale).all() or (self.scale<=0).any()):
            raise ValueError("Invalid training scaler")
        self.net=Direct("LSTM")
        self.net.load_state_dict(cp["state_dict"],strict=True)
        self.net.eval()
        self.features=features
        self.rain=[rain("UPPER_ANICUT",10.88861111,78.58),rain("MUSIRI",10.93805556,78.44027778)]
        self.digest=hashlib.sha256(path.read_bytes()).hexdigest()

        rules=Path(__file__).resolve().parents[1]/"config/forecast_direction.json"
        report=json.loads(rules.read_text()) if rules.exists() else {}
        self.rules=report.get("cases",{}) if report.get("digest")==self.digest else {}

    def gauge_inputs(self,window):
        times=[datetime.fromisoformat(r["timestamp"]) for r in window]
        return [[m.get(t) if window[-1]["source_type"]=="CWC" else None for t in times] for m in self.rain]

    def predict(self,window):
        import torch
        import numpy as np
        times=[datetime.fromisoformat(r["timestamp"]) for r in window]
        if len(times)!=12 or any(b-a!=timedelta(hours=1) for a,b in zip(times,times[1:])):
            raise ValueError("Nonconsecutive hourly window")
        levels=np.array([r["river_level_m"] for r in window],dtype=float)
        # Simulated gauges have no paired CWC rain instruments. Training uses
        # log rainfall zero plus an explicit missing mask in that case.
        gauges=self.gauge_inputs(window)
        availability={k:[v is not None for v in g] for k,g in zip(("upper_anicut","musiri"),gauges)}
        present=tuple(any(v) for v in availability.values())
        case={(True,True):"A",(False,False):"B",(False,True):"C",(True,False):"D"}[present]
        x=np.asarray(self.features(levels,gauges))
        if x.shape!=(12,9) or not np.isfinite(x).all():
            raise ValueError("Invalid gauge input")
        z=((x-self.mean)/self.scale).clip(-10,10)
        tensor=torch.tensor(z[None],dtype=torch.float32)
        with torch.inference_mode():
            raw=self.net(tensor)
        if tuple(raw.shape)!=(1,5) or not torch.isfinite(raw).all():
            raise ValueError("Invalid model output")
        delta=raw[0].tolist()
        base=float(levels[-1])
        rows=[]
        for h,change in zip(HOURS,delta):
            rule=self.rules.get(case,{}).get(str(h))
            small=not rule or abs(change)<=rule["floor_cm"]
            movement="Rising" if change>0 else "Falling" if change<0 else "Stable"
            supported=bool(rule and rule["above_n"]>=30 and not small)
            rows.append(dict(hours=h,time=(times[-1]+timedelta(hours=h)).isoformat(),
                             level=base+change/100,change_cm=change,persistence=base,interval=None,
                             movement=movement,trend=movement if supported else "Direction uncertain",
                             reliability=rule,uncertainty="Interval unavailable"))
        return dict(model="Upper Anicut LSTM · direct 12 h",checkpoint=CHECKPOINT.name,
                    origin=times[-1].isoformat(),rows=rows,authorizes_actions=False,
                    rainfall=availability,rain_case=case,
                    raw_cm=delta,input_shape=list(tensor.shape),checkpoint_sha256=self.digest)
