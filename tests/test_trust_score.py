"""Trust is evidence reliability, independent of hazard, permissions and state."""
import copy
from datetime import timedelta

import pytest

from src.audit_log import AuditLog, read_audit_log
from src.trust_score import compute_trust_score, load_config, validate_config
from src.river_agent_workflow import run_risk_scenario, run_river_workflow, SIMULATED_AS_OF
from src.river_monitoring_agent import parse_timestamp
from src.traffic_integration import simulated_traffic
from tests.test_river_service import make_service, clean_live_session, NOW
from tests.test_risk_assessment import weather_result
from tests.test_dashboard_api import dashboard

AT = parse_timestamp(SIMULATED_AS_OF)


@pytest.fixture
def result(tmp_path):
    return run_risk_scenario("simulated-high-risk", make_service(tmp_path),
                             AuditLog(tmp_path / "trust.jsonl"), include_evidence=True)


def record(result, kind="RIVER_LEVEL"):
    return next(r for r in result["evidence_layer"]["records"] if r["kind"] == kind)


def score(result, at=AT):
    return compute_trust_score(result, now=at)


def test_explainable_deterministic_and_non_mutating(result):
    original = copy.deepcopy(result)
    a = score(result)
    assert a == score(result) and result == original
    assert a["status"] == "SCORED" and 0 <= a["score"] <= 100
    assert a["uncapped_score"] == round(sum(x["contribution"] for x in a["agents"].values()), 2)
    for agent in a["agents"].values():
        assert all(f["explanation"] for f in agent["factors"].values())
    assert not a["authorizes_actions"] and not a["affects_disaster_state"]


def test_reliable_high_risk_simulation_keeps_explicit_scope(result):
    trust = score(result)
    assert result["risk_assessment"]["risk_level"] == "CRITICAL"
    assert trust["score"] >= 80 and trust["is_simulated"] is True
    assert trust["data_label"] == "SIMULATED EVIDENCE"
    assert result["real_world_capabilities_pending_human_approval"] == []


@pytest.mark.parametrize("kind,agent", [("WEATHER_MODEL", "weather"), ("TRAFFIC_ROUTES", "traffic"), ("RIVER_LEVEL", "river")])
def test_missing_agents_are_zero_without_renormalization(result, kind, agent):
    before = score(result)
    result["evidence_layer"]["records"] = [r for r in result["evidence_layer"]["records"] if r["kind"] != kind]
    after = score(result)
    assert after["agents"][agent]["score"] == 0
    assert after["score"] < before["score"]
    assert sum(a["weight"] for a in after["agents"].values()) == 1
    assert after["score"] <= (29 if agent == "river" else 79)


@pytest.mark.parametrize("kind", ["RIVER_LEVEL", "WEATHER_MODEL", "TRAFFIC_ROUTES"])
def test_stale_timestamps_override_fresh_labels(result, kind):
    before = score(result)
    r = record(result, kind)
    key = "retrieved_at" if kind == "TRAFFIC_ROUTES" else "observed_at"
    r[key] = (AT-timedelta(days=1)).isoformat()
    r["freshness"]["status"] = "FRESH"
    after = score(result)
    assert after["score"] < before["score"]
    assert after["score"] <= (59 if kind == "RIVER_LEVEL" else 79)


@pytest.mark.parametrize("time", [None, "not a time", "2026-10-10T12:00:00", (AT+timedelta(hours=1)).isoformat()])
def test_bad_river_timestamps_are_not_trusted(result, time):
    record(result)["observed_at"] = time
    trust = score(result)
    assert trust["agents"]["river"]["score"] == 0 and trust["score"] <= 59


def test_scope_mismatch_zeroes_agent(result):
    record(result, "WEATHER_MODEL")["evidence_class"] = "MODEL_ESTIMATE"
    assert score(result)["agents"]["weather"]["score"] == 0


def test_conflicts_reduce_trust_and_resolution_restores_it(result):
    good = score(result)
    result["conflicts_remaining"] = 1
    blocked = score(result)
    assert blocked["score"] <= 59 and blocked["score"] < good["score"]
    result["conflicts_remaining"] = 0
    assert score(result) == good


def test_closure_is_not_a_data_quality_penalty(result, tmp_path):
    open_result = run_risk_scenario("simulated-high-risk", make_service(tmp_path),
        AuditLog(tmp_path / "open.jsonl"), traffic=simulated_traffic("normal_flow", AT))
    assert score(result)["agents"]["traffic"]["score"] == score(open_result)["agents"]["traffic"]["score"]


def test_invalid_primary_and_incomplete_audit_are_capped(result):
    record(result)["validation"]["status"] = "INVALID"
    assert score(result)["score"] <= 59
    result["evidence_layer"]["audit_complete"] = False
    assert score(result)["score"] <= 29


@pytest.mark.parametrize("bad", [None, [], {}, {"risk_assessment": {"assessment_mode": "unknown"}}])
def test_invalid_inputs_produce_no_score(bad):
    trust = score(bad)
    assert trust["status"] == "UNAVAILABLE" and trust["score"] is None


def test_duplicate_record_cannot_inflate_score(result):
    result["evidence_layer"]["records"].append(copy.deepcopy(record(result)))
    assert score(result)["score"] is None


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), "74.5"])
def test_missing_or_nonfinite_river_values_are_not_trusted(result, value):
    record(result)["value"]["river_level_m"] = value
    assert score(result)["score"] <= 59


def test_historical_score_cannot_imply_current_conditions(result):
    result["risk_assessment"]["assessment_mode"] = "historical"
    for r in result["evidence_layer"]["records"]:
        if r["evidence_class"] == "SIMULATED":
            r["evidence_class"] = "HISTORICAL_NOT_CURRENT"
    trust = score(result)
    assert trust["score"] <= 49 and trust["data_label"] == "HISTORICAL EVIDENCE"


@pytest.mark.parametrize("field,value", [("agent_weights", {"river": 1}), ("factor_weights", {}),
    ("bands", {"HIGH": 20, "MODERATE": 60, "LOW": 30}), ("future_skew_minutes", float("nan")),
    ("caps", {"missing_river": 200})])
def test_invalid_rubric_fails_closed(result, field, value):
    config = load_config(); config[field] = value
    with pytest.raises(ValueError):
        validate_config(config)
    assert compute_trust_score(result, now=AT, config=config)["score"] is None


def test_real_workflow_and_dashboard_share_score_and_audit(tmp_path, usable_live_traffic):
    weather = weather_result(0, 0, retrieved_at=NOW, simulated=False)
    result = run_river_workflow(make_service(tmp_path, clean_live_session()),
        AuditLog(tmp_path / "real.jsonl"), mode="live", weather=weather, traffic=usable_live_traffic)
    assert result["trust"]["is_simulated"] is False and result["trust"]["score"] >= 60
    event = next(e for e in read_audit_log(tmp_path / "real.jsonl") if e["event"] == "trust_score_computed")
    assert event["details"]["trust"]["score"] == result["trust"]["score"]
    doc, _ = dashboard(tmp_path, clean_live_session(), weather=lambda: weather,
        traffic_fetcher=lambda: usable_live_traffic).get("real")
    assert doc["trust"] == result["trust"]


def test_scoring_failure_does_not_change_hazard_or_permissions(tmp_path, monkeypatch):
    from src import trust_score
    def run(name):
        return run_risk_scenario("simulated-high-risk", make_service(tmp_path), AuditLog(tmp_path / name))
    good = run("good.jsonl")
    monkeypatch.setattr(trust_score, "load_config", lambda: (_ for _ in ()).throw(ValueError("bad config")))
    failed = run("bad.jsonl")
    assert failed["trust"]["score"] is None
    assert failed["risk_assessment"] == good["risk_assessment"]
    assert failed["capability_decisions"] == good["capability_decisions"]
    assert failed["state_evaluation"] == good["state_evaluation"]


@pytest.mark.parametrize("event", ["trust_score_computed", "river_workflow_completed"])
def test_audit_failure_never_leaves_a_trusted_score(tmp_path, event):
    class BrokenAudit(AuditLog):
        def log(self, run_id, name, **details):
            if name == event:
                self.write_errors.append("test audit failure")
                return False
            return super().log(run_id, name, **details)
    result = run_risk_scenario("simulated-high-risk", make_service(tmp_path), BrokenAudit(tmp_path / "bad.jsonl"))
    assert result["trust"]["score"] is None
    assert not result["real_world_capabilities_pending_human_approval"]
