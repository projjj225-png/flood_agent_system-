"""Isolated clock-by-clock replay. Forecasts and future targets never enter this module."""
import copy
import csv
from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from src.river_agent_workflow import run_river_workflow, DEFAULT_CAPABILITIES
from src.river_service import RiverEvidenceService
from src.audit_log import AuditLog


def replay(service, observations):
    times=[datetime.fromisoformat(o["time"]) for o in observations]
    if not times or any(b-a!=timedelta(hours=1) for a,b in zip(times,times[1:])):
        raise ValueError("Continuous measured observations required")
    cfg=copy.deepcopy(service.config)
    source=service.resolve_path(cfg["historical"]["path"])
    # Preserve raw rejects for the configured quality window and six-hour spike history.
    start=times[0]-timedelta(hours=cfg["quality_window_hours"]+6)
    with source.open(encoding="utf-8-sig",newline="") as fh:
        reader=csv.DictReader(fh)
        rows=[r for r in reader if start<=datetime.fromisoformat(r["timestamp"])<=times[-1]]
    events=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        cfg["outputs"]["audit_log"]=str(root/"river.jsonl")
        cfg["historical"]["path"]=str(root/"gauge.csv")
        cfg["cross_check"]["paths"]=[]
        record=None
        for now,obs in zip(times,observations):
            with (root/"gauge.csv").open("w",encoding="utf8",newline="") as handle:
                writer=csv.DictWriter(handle,fieldnames=reader.fieldnames)
                writer.writeheader()
                writer.writerows(r for r in rows if datetime.fromisoformat(r["timestamp"])<=now)
            clock=lambda:now
            local=RiverEvidenceService(cfg,base_dir=service.base_dir,clock=clock)
            workflow=run_river_workflow(local,AuditLog(root/"workflow.jsonl",clock=clock),
                mode="historical",as_of=now,state_record=record,
                disaster_state=record["state"] if record else "NORMAL",
                capabilities=DEFAULT_CAPABILITIES+("prepare_recovery_assessment",),
                cross_check_paths=[],independent_paths=[],include_evidence=True)
            ev=workflow["evidence"]
            if (datetime.fromisoformat(ev["observed_at"])!=now or ev["station_id"]!="UPPER_ANICUT"
                    or abs(ev["river_level_m"]-obs["level_m"])>1e-7):
                raise ValueError("Archived gauge and QC time series disagree")
            state=workflow["state_evaluation"]
            record=state["record"]
            risk=workflow["risk_assessment"]
            layer=workflow["evidence_layer"]
            events.append(dict(time=obs["time"],level_m=obs["level_m"],source=workflow["source_label"],
                evidence_id=ev["evidence_id"],quality=workflow["evidence_quality"],
                verification=layer["records"][0]["validation"]["status"],
                confidence=risk["evidence_quality"]["confidence"],risk=risk["risk_level"],
                condition=state["condition"],outcome=state["outcome"],reason=state["reason"],
                current=state["current_state"],result=state["resulting_state"],
                decisions=[{k:d.get(k) for k in ("capability","allowed","reason","state")}
                           for d in workflow["capability_decisions"]]))
    return dict(scope="HISTORICAL_ONLY",authorizes_actions=False,events=events,
                initialization="NORMAL policy starting point only. No historical state record supplied.",
                thresholds_configured=bool(cfg.get("thresholds_path")),independent_source=False)
