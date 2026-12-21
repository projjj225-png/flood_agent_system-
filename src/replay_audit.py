"""Replay all complete test origins, tracking overlapping hourly policy checks separately."""
import json
from collections import Counter
from datetime import datetime,timedelta
from src.historical_decisions import replay
from src.river_service import RiverEvidenceService
from src.river_lstm_forecast import REPORT_PATH,MODEL_DIR,_save_json


def audit():
    doc=json.loads(REPORT_PATH.read_text())
    measured={r["origin"]:r["persistence_m"] for r in doc["historical_predictions"]}
    # A window can begin before the first eligible forecast, read QC measurements directly.
    from src.hydro_analysis import load_analysis_inputs
    data=load_analysis_inputs()
    if not data["loaded"]["UPPER_ANICUT"]["identity"]["verified"]:
        raise ValueError("Station identity failed")
    levels={r["observed_at"]:r["river_level_m"] for r in data["qc"]["UPPER_ANICUT"][0]}
    service=RiverEvidenceService.from_file()
    counters={k:Counter() for k in ("verification","quality","confidence","risk","condition","outcome")}
    transitions=[]
    observed=set()
    for origin in doc["eligible_origins"]:
        t=datetime.fromisoformat(origin)
        assert measured[origin]==levels[t]
        inputs=[{"time":k.isoformat(),"level_m":levels[k]} for k in
                (t-timedelta(hours=i) for i in reversed(range(doc["window_hours"])))]
        events=replay(service,inputs)["events"]
        for e in events:
            observed.add(e["time"])
            if e["current"]!=e["result"]:
                transitions.append([origin,e["time"],e["current"],e["result"]])
        for key in counters:
            counters[key][events[-1][key]]+=1
    result=dict(origins=len(doc["eligible_origins"]),distinct_hours=len(observed),origin_counts=counters,
                transitions=transitions,scope="isolated historical windows",authorizes_actions=False)
    _save_json(MODEL_DIR/"rolling_final"/"decisions.json",result)
    print(result)


if __name__=="__main__":
    audit()
