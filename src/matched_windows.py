"""Score only common historical origins, including the sparse 48 hour lookback."""
import json
from src.river_lstm_forecast import HORIZONS, MODEL_DIR, _metric, _save_json


def compare():
    root=MODEL_DIR/"rolling_final"
    files={w:json.loads((root/f"predictions_{w}.json").read_text()) for w in (6,12,24,48)}
    results={}
    for windows in ((6,12),(6,12,24),(6,12,24,48)):
        group=results[",".join(map(str,windows))]={}
        for h in map(str,HORIZONS):
            keys=sorted(set.intersection(*[{t for t,r in files[w].items() if h in r} for w in windows]))
            ref=[files[12][t][h] for t in keys]
            actual=[r["actual"] for r in ref]
            base=[r["persistence"] for r in ref]
            metrics={name:_metric([r[name] for r in ref],actual,base) for name in ("original","persistence")}
            for w in windows:
                values=[files[w][t][h] for t in keys]
                assert [r["actual"] for r in values]==actual and [r["persistence"] for r in values]==base
                for model in ("LSTM","GRU","Ridge"):
                    metrics[f"{model}_{w}"]=_metric([r[model] for r in values],actual,base)
            group[h]=dict(origins=keys,metrics=metrics)
        print(windows,[len(v["origins"]) for v in group.values()])
    _save_json(root/"matched_windows.json",results)


if __name__=="__main__":
    compare()
