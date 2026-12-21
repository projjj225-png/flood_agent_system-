"""Authenticated operator batch. Never writes to CWC records or the evidence workflow."""
import json
from datetime import datetime, timedelta
from src.river_lstm_forecast import ROOT, forecast_now


def evaluate_batch(dashboard, body):
    now = dashboard.service.clock()
    qc = json.loads((ROOT/"config/river_qc.json").read_text())["UPPER_ANICUT"]
    if not isinstance(body,dict) or body.get("station_id")!="UPPER_ANICUT":
        raise ValueError("Upper Anicut station ID required")
    for key in ("operator","source_reference"):
        if not isinstance(body.get(key),str) or not 3<=len(body[key].strip())<=200:
            raise ValueError("Operator and gauge log reference required")
    rows = body.get("observations")
    if not isinstance(rows,list) or not 1<=len(rows)<=48:
        raise ValueError("Supply 1 to 48 hourly gauge readings")
    accepted = []
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("observed_at"),str):
            raise ValueError("ISO observation time required")
        t = datetime.fromisoformat(row["observed_at"])
        v = row.get("level_m")
        if t.tzinfo is None or t>now or type(v) not in (float,int) or not qc["valid_min_m"]<=v<=qc["valid_max_m"] or v in qc["invalid_values_m"]:
            raise ValueError("Invalid gauge time or level")
        if accepted and (t-accepted[-1]["observed_at"]!=timedelta(hours=1)
                         or abs(v-accepted[-1]["river_level_m"])>qc["max_jump_m"]):
            raise ValueError("Hourly order or jump check failed")
        accepted.append(dict(observed_at=t,river_level_m=v,station_id="UPPER_ANICUT",source_type="manual"))
    if now-accepted[-1]["observed_at"]>timedelta(hours=3):
        raise ValueError("Stale manual input")
    if dashboard.analysis().get("error"):
        raise ValueError("Model analysis unavailable")
    if not dashboard._audit().log("manual-gauge","MANUAL_INPUT",operator=body["operator"],
                                 source_reference=body["source_reference"],observations=rows,authorizes_actions=False):
        raise ValueError("Audit unavailable")
    forecasts = forecast_now(dashboard._analysis_eval,accepted,dashboard.service.clock(),manual=True)
    for point in forecasts:
        point.update(data_source="MANUAL GAUGE / OPERATOR ATTESTED",data_quality_status="MANUAL_QC_ONLY")
    return dict(scope="MANUAL_GAUGE_ONLY",live=forecasts,authorizes_actions=False,affects_live_state=False)
