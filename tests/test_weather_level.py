"""Research regression checks using downloaded observations, no network or simulated levels."""
from datetime import datetime, timedelta
import json
import numpy as np
import pytest
from src import weather_level_service as service
from src.weather_level_model import H, inputs
from src.weather_level_data import DATA, OUT, IST
from src.train_weather_level import targets


@pytest.fixture(scope="module")
def history():
    if not (OUT/"metrics.json").exists():
        pytest.skip("Train the weather LSTM before running archive checks")
    report = json.loads((OUT/"metrics.json").read_text())
    example = report["examples"][-1]
    origin = datetime.fromisoformat(example["origin"])
    local, upstream = [json.loads((DATA/f"{site}_2025.json").read_text()) for site in ("upper_anicut","musiri")]
    return report, example, origin, local, upstream


def test_exact_archive_replay(history):
    report, example, origin, local, upstream = history
    result = service.infer(origin,report,local,upstream)
    assert [p["hours"] for p in result]==list(H)
    np.testing.assert_allclose([p["predicted_m"] for p in result],
                               [p["predicted_m"] for p in example["points"]],atol=.00002)
    assert all(p["interval"][0] <= p["predicted_m"] <= p["interval"][1] for p in result)


def test_weather_cutoff(history):
    _,_,t,a,b = history
    def truncate(doc):
        i = doc["hourly"]["time"].index(int(t.timestamp()))
        return {"hourly":{key:values[:i] for key,values in doc["hourly"].items()}}
    times, seq = inputs([a],[b],t)
    assert times[-1]==t
    np.testing.assert_array_equal(seq,inputs([truncate(a)],[truncate(b)],t)[1])
    with pytest.raises(ValueError,match="missing"):
        service.infer(t+timedelta(hours=1),history[0],truncate(a),truncate(b))


def test_split_boundary(history):
    points = history[1]["points"]
    observed = {datetime.fromisoformat(r["time"]):r["level_m"] for r in points}
    assert np.isfinite(targets([history[2]],observed)).all()
    # Test partitioning independently of whether a reading exists.
    boundary = datetime(2024,12,31,23,tzinfo=IST)
    class Probe(dict):
        def get(self,t,default):
            assert t.year<=2024
            return default
    assert np.isnan(targets([boundary],Probe())).all()


def test_model_isolation(history, monkeypatch):
    report,_,origin,local,upstream=history
    monkeypatch.setattr(service,"fetch",lambda name:local if name=="upper_anicut" else upstream)
    result=service.evaluate(origin)
    assert not any(result[k] for k in ("measured","operational","authorizes_actions","affects_risk_assessment"))
    assert result["weather_status"]=="READY"
    assert result["method"]=="WEATHER_LSTM"
    assert len(result["predictions"])==6 and len(result["recent"])==12
    assert result["checks"]==report["checks"]
    if not report["display"]:
        assert result["validation"]=="INSUFFICIENT_SKILL"


def test_outage(monkeypatch):
    if not (OUT/"metrics.json").exists():
        pytest.skip("Requires saved weather evaluation")
    def offline(site):
        raise OSError("Offline")
    monkeypatch.setattr(service,"fetch",offline)
    result=service.evaluate(datetime.now(IST))
    assert result["method"]=="SEASONAL_MEDIAN"
    assert not result["operational"] and not result["authorizes_actions"]
    assert len(result["predictions"])==6
    assert all(p["samples"]>=10 and p["years"]>=2 for p in result["predictions"])
    assert all("interval" not in p for p in result["predictions"])


def test_missing_checkpoint(history,monkeypatch,tmp_path):
    import shutil
    for name in ("metrics.json","seasonal_levels.json"):
        shutil.copyfile(OUT/name,tmp_path/name)
    monkeypatch.setattr(service,"OUT",tmp_path)
    monkeypatch.setattr(service,"fetch",lambda site: history[3 if site=="upper_anicut" else 4])
    d=service.evaluate(history[2])
    assert d["method"]=="SEASONAL_MEDIAN"
    assert d["weather_status"]=="UNAVAILABLE"
    assert "FileNotFoundError" in d["diagnostics"][0]


def test_missing_all_artifacts(monkeypatch,tmp_path):
    monkeypatch.setattr(service,"OUT",tmp_path)
    d=service.evaluate(datetime.now(IST))
    assert d["status"]=="UNAVAILABLE" and not d["predictions"]
    assert not d["authorizes_actions"] and not d["operational"]
