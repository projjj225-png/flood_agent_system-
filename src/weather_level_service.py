"""Read-only research output. No calls into evidence or authorization workflows."""
from datetime import datetime, timedelta
from functools import lru_cache
import hashlib
import json
import math
from statistics import median
import threading
import time

from src.weather_level_data import IST, OUT, fetch

_lock = threading.Lock()
_cache = {}
FLAGS = dict(scope="WEATHER_RESEARCH", measured=False, authorizes_actions=False,
             affects_risk_assessment=False, operational=False)
LEADS = (0, 1, 3, 6, 12, 24)
HISTORY = 12


def _row(origin, h, value, base, **meta):
    if not math.isfinite(value):
        raise ValueError("Invalid level")
    change = (value-base)*100
    return dict(hours=h, time=(origin+timedelta(hours=h)).isoformat(),
                predicted_m=value, change_cm=change,
                trend="Rising" if change>.1 else "Falling" if change<-.1 else "Stable", **meta)


def model_run(now, report, local, upstream):
    import numpy as np
    import torch
    from src.weather_level_model import WeatherLSTM, FEATURES, H, inputs, normalize, predict

    origin = now.astimezone(IST).replace(minute=0, second=0, microsecond=0)
    times, x = inputs([local], [upstream], origin)
    if times[-1] != origin:
        raise ValueError("Latest completed weather hour is missing")
    cp = OUT/"weather_direct.pt"
    if hashlib.sha256(cp.read_bytes()).hexdigest() != report["checkpoint_sha256"]:
        raise ValueError("Checkpoint differs from evaluation")
    state = torch.load(cp, map_location="cpu", weights_only=True)
    if state["features"] != FEATURES or state["horizons"] != H or H != LEADS:
        raise ValueError("Incompatible weather model")
    z = normalize(x[-HISTORY-1:], state["mean"].numpy(), state["scale"].numpy())
    model = WeatherLSTM()
    model.load_state_dict(state["state"])
    values = predict(model, z, state["center"], state["spread"]).astype(float)
    if not np.isfinite(values).all():
        raise ValueError("Invalid numerical result")
    y = values[-1].tolist()
    rows = []
    for h,v,metric in zip(H,y,report["horizons"],strict=True):
        if metric["hours"]!=h:
            raise ValueError("Interval mismatch")
        r = metric["models"]["lstm"]["test"]["half_width_m"]
        if not math.isfinite(r) or r < 0:
            raise ValueError("Invalid prediction interval")
        row = _row(origin,h,v,y[0],interval=[v-r,v+r])
        if h and abs(v-y[0]) <= r+report["horizons"][0]["models"]["lstm"]["test"]["half_width_m"]:
            row["trend"] = "Direction uncertain"
        rows.append(row)
    # Recompute earlier nowcasts with each hour's own past-only input sequence.
    recent = [_row(origin,i,float(v),y[0]) for i,v in enumerate(values[:-1,0],1-len(values))]
    return rows, recent


def infer(now, report, local, upstream):
    return model_run(now,report,local,upstream)[0]


def _day(t):
    # Leap-year calendar keeps March through December aligned across years.
    return t.replace(year=2000).timetuple().tm_yday


@lru_cache(maxsize=2)
def _calendar(path, version):
    grouped = [[] for _ in range(24)]
    for stamp, value in json.loads(path.read_text()):
        t = datetime.fromisoformat(stamp).astimezone(IST)
        if 2021 <= t.year <= 2025 and not t.minute and math.isfinite(value):
            grouped[t.hour].append((_day(t),t,value))
    return grouped


def seasonal(origin):
    path = OUT/"seasonal_levels.json"
    grouped = _calendar(path,path.stat().st_mtime_ns)
    def estimate(h):
        target = origin + timedelta(hours=h)
        day = _day(target)
        for radius in (7,15,30,45):
            matches = [(t,v) for d,t,v in grouped[target.hour]
                       if t < min(origin,target) and min(abs(d-day),366-abs(d-day))<=radius]
            years = len({t.year for t,_ in matches})
            if len(matches)>=10 and years>=2:
                return median(v for _,v in matches),dict(samples=len(matches),years=years,window_days=radius)
        raise ValueError("Insufficient same-hour CWC history")
    base = estimate(0)[0]
    def point(h):
        v,meta=estimate(h)
        return _row(origin,h,v,base,**meta)
    return [point(h) for h in LEADS], [point(h) for h in range(-HISTORY,0)]


def evaluate(now):
    origin = now.astimezone(IST).replace(minute=0,second=0,microsecond=0)
    result = dict(**FLAGS,origin=origin.isoformat(),predictions=[],recent=[],checks={},
                  validation="UNKNOWN",horizons=[],diagnostics=[],weather_status="NOT_CHECKED")
    step = "Evaluation report"
    try:
        report = json.loads((OUT/"metrics.json").read_text())
        passed = report["display"] is True and bool(report["checks"]) and all(report["checks"].values())
        result.update(trained_at=report["created"],checks=report["checks"],horizons=report["horizons"],
                      validation="EXPERIMENTAL" if passed else "INSUFFICIENT_SKILL")
        step = "Upper Anicut weather"
        local = fetch("upper_anicut")
        step = "Musiri weather"
        upstream = fetch("musiri")
        step = "Weather inputs and LSTM checkpoint"
        rows, recent = model_run(now,report,local,upstream)
        # Research display eligibility is separate from skill and authorization.
        result.update(weather_through=(origin-timedelta(hours=1)).isoformat(),weather_status="READY",
                      status="ESTIMATED",method="WEATHER_LSTM",predictions=rows,recent=recent)
    except Exception as exc:
        detail = str(exc) if isinstance(exc,ValueError) else type(exc).__name__
        result["diagnostics"].append(f"{step} · {detail}")
        result["weather_status"]="UNAVAILABLE"
        try:
            rows, recent = seasonal(origin)
            result.update(status="ESTIMATED",method="SEASONAL_MEDIAN",predictions=rows,recent=recent)
        except (OSError,ValueError,KeyError,TypeError,IndexError) as error:
            result.update(status="UNAVAILABLE",method=None)
            result["diagnostics"].append("Seasonal CWC history · "+type(error).__name__)
    result["generated_at"]=datetime.now(IST).isoformat()
    return result


def weather_report():
    with _lock:
        now = datetime.now(IST)
        hour = now.strftime("%Y%m%d%H")
        if _cache.get("hour")==hour and time.monotonic()<_cache["expiry"]:
            return _cache["value"]
        result = evaluate(now)
        ttl = 300 if result.get("method")=="WEATHER_LSTM" else 60
        _cache.update(hour=hour, expiry=time.monotonic()+ttl, value=result)
        return result
