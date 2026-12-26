import json
from pathlib import Path
from datetime import datetime
import pytest
from src.rolling_forecast import OUT, H, research_run
from src.river_lstm_forecast import REPORT_PATH
from src.historical_decisions import replay
from src.river_service import RiverEvidenceService


@pytest.fixture(scope="module")
def archived():
    if not (OUT/"report.json").exists():
        pytest.skip("Run src.rolling_forecast first")
    raw = Path(__file__).resolve().parents[1] / "data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv"
    if not raw.is_file():
        pytest.skip("Requires the local CWC export documented in README.md")
    from src.hydro_analysis import load_analysis_inputs
    from src.river_lstm_forecast import evaluate,historical_forecast
    data=load_analysis_inputs()
    a=data["qc"][data["primary"]][0]
    ev=evaluate(a)
    return historical_forecast(ev,a,ev["eligible_origins"][0])


def test_direct_replay(archived):
    report=json.loads((OUT/"report.json").read_text())
    r=research_run(archived["observations"],report["fingerprint"])
    assert r["operational"] is False
    saved=json.loads((OUT/"predictions_12.json").read_text())[archived["origin"]]
    assert len(r["values"])==5
    for h,p in zip(H,r["values"]):
        assert abs(p-saved[str(h)]["LSTM"])<.0001
    assert research_run(archived["observations"],"wrong") is None


def test_matched_evaluation(archived):
    report=json.loads((OUT/"report.json").read_text())
    old=json.loads(REPORT_PATH.read_text())
    trial=report["windows"]["12"]
    for h in old["horizons"]:
        models=trial["metrics"][str(h["horizon_hours"])]
        assert {m["samples"] for m in models.values()}=={h["models"]["lstm"]["test"]["samples"]}
        assert models["original"]["mae_m"]==pytest.approx(h["models"]["lstm"]["test"]["mae_m"])
    for fold in trial["LSTM"]["folds"]:
        assert fold["train_end"]<fold["stop_end"]<fold["end"]


def test_replay_isolation(archived,tmp_path):
    service=RiverEvidenceService.from_file()
    service.audit.path=tmp_path/"live.jsonl"
    result=replay(service,archived["observations"])
    assert not service.audit.path.exists()
    assert len(result["events"])==12 and not result["authorizes_actions"]
    for event,o in zip(result["events"],archived["observations"]):
        assert event["time"]==o["time"] and event["level_m"]==o["level_m"]
        assert datetime.fromisoformat(event["time"])<=datetime.fromisoformat(archived["origin"])
        for decision in event["decisions"]:
            if decision["capability"] in ("prepare_advisory","propose_evacuation_plan","request_human_emergency_authorization"):
                assert not decision["allowed"]
