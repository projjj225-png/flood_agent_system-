"""Independent research model. No gauge variables, forecast leads or future weather as inputs."""
from datetime import datetime, timedelta
import numpy as np
import torch
from torch import nn
from src.weather_level_data import IST, VARS

H = (0, 1, 3, 6, 12, 24)
WINDOW = 24
ACCUM = (3, 6, 12, 24, 48, 72)
FEATURES = [*VARS, "musiri_rain",
            *[f"{site}_{n}h" for site in ("local", "musiri", "precipitation") for n in ACCUM],
            "annual_sin", "annual_cos", "daily_sin", "daily_cos"]


class WeatherLSTM(nn.Module):
    def __init__(self):
        super().__init__()
        self.lstm = nn.LSTM(len(FEATURES), 24, batch_first=True)
        self.head = nn.Sequential(nn.Dropout(0.15), nn.Linear(24, len(H)))

    def forward(self, x):
        return self.head(self.lstm(x)[0][:, -1])


def series(docs, keys, cutoff):
    rows = {}
    for doc in docs:
        h = doc["hourly"]
        for i, stamp in enumerate(h["time"]):
            if stamp >= cutoff:
                continue
            if stamp in rows:
                raise ValueError("Duplicate weather timestamp")
            rows[stamp] = [h[k][i] for k in keys]
    return rows


def inputs(local, upstream, cutoff):
    """A sequence at t ends at t-1 h. No interpolation or zero filling."""
    local = series(local, VARS, cutoff.timestamp())
    upstream = series(upstream, ["rain"], cutoff.timestamp())
    times = sorted(local.keys() & upstream.keys())
    if len(times) < WINDOW + max(ACCUM) - 1:
        raise ValueError("Insufficient weather history")
    if np.any(np.diff(times) != 3600):
        raise ValueError("Weather timeline contains a gap")
    raw = np.asarray([local[t]+upstream[t] for t in times], dtype=float)
    if (not np.isfinite(raw).all() or (raw[:, 1:] < 0).any() or (raw[:, 1] > 100).any()
            or (raw[:, 4] > 1).any()):
        raise ValueError("Missing or invalid weather values")
    origins = [datetime.fromtimestamp(t, IST)+timedelta(hours=1) for t in times]
    phase = np.array([[2*np.pi*(t.timetuple().tm_yday-1)/365.25, 2*np.pi*t.hour/24] for t in origins])
    roll = []
    for rain in (raw[:, 3], raw[:, 5], raw[:, 2]):
        sums = np.r_[0., np.cumsum(rain)]
        for n in ACCUM:
            roll.append(np.log1p(np.maximum(0, sums[1:] - sums[np.maximum(0, np.arange(len(rain))+1-n)])))
    raw[:, [2, 3, 5]] = np.log1p(raw[:, [2, 3, 5]])
    features = np.column_stack([raw, *roll, np.sin(phase[:, 0]), np.cos(phase[:, 0]),
                                np.sin(phase[:, 1]), np.cos(phase[:, 1])]).astype("float32")
    seq = np.lib.stride_tricks.sliding_window_view(features[max(ACCUM)-1:], WINDOW, axis=0)
    return origins[-len(seq):], seq.transpose(0, 2, 1)


def normalize(x, mean, scale):
    return np.clip((x-mean)/scale, -8, 8).astype("float32")


def predict(model, z, center, spread):
    model.eval()
    with torch.inference_mode():
        return np.concatenate([model(batch).numpy() for batch in torch.from_numpy(z).split(512)]) * spread + center
