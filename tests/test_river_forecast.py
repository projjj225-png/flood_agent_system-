"""CWC LSTM forecasting uses only QC-accepted continuous measured windows."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from src.hydro_analysis import load_analysis_inputs
from src import river_lstm_forecast as lstm
from src.river_forecast import evaluate, forecast_now, public


@pytest.fixture(scope="module", autouse=True)
def require_cwc_export():
    raw = Path(__file__).resolve().parents[1] / "data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv"
    if not raw.is_file():
        pytest.skip("Requires the local CWC export documented in README.md")


def accepted_cwc():
    inputs = load_analysis_inputs()
    return inputs, inputs["qc"][inputs["primary"]][0]


def test_cwc_windows_are_continuous_hourly_and_never_filled():
    inputs, accepted = accepted_cwc()
    samples, info = lstm.continuous_samples(accepted)
    accepted_times = {o["observed_at"] for o in accepted}
    assert info["accepted_observations"] == len(accepted)
    assert info["gaps_over_one_hour"] > 0
    for sample in samples:
        origin = sample["origin"]
        assert all(origin - timedelta(hours=k) in accepted_times for k in range(lstm.WINDOW))
        assert sample["target_time"] == origin + timedelta(hours=1)
    assert inputs["primary"] == "UPPER_ANICUT"


def test_forecast_report_never_claims_live_data_or_authority(monkeypatch, tmp_path):
    inputs, accepted = accepted_cwc()
    monkeypatch.setattr(lstm, "MODEL_PATH", tmp_path / "missing.pt")
    monkeypatch.setattr(lstm, "REPORT_PATH", tmp_path / "missing.json")
    result = evaluate(accepted, inputs["primary"])
    assert result["models_compared"] == ["lstm", "persistence"]
    assert result["affects_risk_assessment"] is False
    assert result["affects_disaster_state"] is False
    assert result["authorizes_actions"] is False
    assert all(not h["published"] for h in result["horizons"])
    json.dumps(public(result))


def test_historic_cwc_is_never_reported_as_current_forecast(monkeypatch, tmp_path):
    inputs, accepted = accepted_cwc()
    monkeypatch.setattr(lstm, "MODEL_PATH", tmp_path / "missing.pt")
    monkeypatch.setattr(lstm, "REPORT_PATH", tmp_path / "missing.json")
    evaluation = evaluate(accepted, inputs["primary"])
    now = datetime.now(timezone.utc)
    result = forecast_now(evaluation, accepted, now)
    assert len(result) == 5
    assert all(r["predicted_level_m"] is None for r in result)
    assert all(r["status"] == "NO_FORECAST_INPUT_STALE" for r in result)
    assert all(r["latest_observed_level_m"] is not None for r in result)


def test_real_inference_matches_saved_holdout():
    import pytest
    if not lstm.REPORT_PATH.exists():
        pytest.skip("Requires trained checkpoint")
    inputs,accepted = accepted_cwc()
    report = evaluate(accepted,inputs["primary"])
    origin = report["eligible_origins"][0]
    result = lstm.historical_forecast(report,accepted,origin)
    assert len(result["observations"]) == report["window_hours"]
    assert result["affects_live_state"] is False
    saved = [r for r in report["historical_predictions"] if r["origin"]==origin]
    assert len(saved)==len(result["predictions"])==5
    for row,ref in zip(result["predictions"],saved):
        assert row["actual_m"]==ref["actual_m"]
        assert abs(row["predicted_m"]-ref["predicted_m"])<.0001
    with pytest.raises(ValueError):
        lstm.historical_forecast(report,accepted,report["data"]["first"])
