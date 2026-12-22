"""Integration contracts: real pipeline, fabricated traffic and no external network."""
import copy
from src.river_monitoring_agent import parse_timestamp, validate_thresholds
from src.river_agent_workflow import SIMULATED_AS_OF
from datetime import timedelta

import pytest

from src.audit_log import AuditLog
from src.capability_control import REAL_WORLD_CAPABILITIES
from src.disaster_state_manager import evaluate_state, new_state_record
from src.risk_assessment import assess_flood_risk
from src.river_agent_workflow import run_risk_scenario, run_river_workflow
from src.traffic_agent import SOURCE_TYPE_LIVE
from src.traffic_integration import assess_traffic, simulated_traffic
from tests.test_disaster_state_manager import inputs, START, CFG, RISK_CFG
from tests.test_dashboard_api import dashboard
from tests.test_risk_assessment import weather_result
from tests.test_river_service import make_service, clean_live_session, NOW, TEST_THRESHOLDS


def report(name="normal_flow", at=NOW, real=False):
    value = simulated_traffic(name, at)
    if real:
        value.update(mode="live", is_simulated=False, source_type=SOURCE_TYPE_LIVE)
    return value


@pytest.mark.parametrize("name,expected", [
    ("normal_flow", "ROUTES_USABLE"), ("flood_road_closure", "ROUTE_BLOCKED"),
    ("degraded_data", "ROUTES_UNCERTAIN"), ("evacuation_congestion", "ROUTES_UNCERTAIN")])
def test_route_assessment(name, expected):
    view = assess_traffic(report(name), "simulated", NOW)
    assert view["status"] == expected
    assert view["all_routes_usable"] == (expected == "ROUTES_USABLE")


@pytest.mark.parametrize("mutation,scope,reason", [
    ({"retrieved_at": (NOW-timedelta(hours=2)).isoformat()}, "simulated", "TRAFFIC_STALE"),
    ({"retrieved_at": (NOW+timedelta(hours=1)).isoformat()}, "simulated", "TRAFFIC_FUTURE_TIMESTAMP"),
    ({"retrieved_at": "invalid"}, "simulated", "TRAFFIC_TIMESTAMP_MISSING"),
    ({"is_simulated": False}, "simulated", "TRAFFIC_LABEL_MISMATCH"),
    ({}, "real", "TRAFFIC_SCOPE_MISMATCH"),
    ({}, "historical", "TRAFFIC_SCOPE_MISMATCH"),
    ({"status": "DATA_UNAVAILABLE"}, "simulated", "TRAFFIC_UNAVAILABLE"),
])
def test_unusable_evidence_is_never_safe(mutation, scope, reason):
    traffic = report(); traffic.update(mutation)
    view = assess_traffic(traffic, scope, NOW)
    assert reason in view["reasons"] and not view["usable_routes"]


@pytest.mark.parametrize("traffic", [None, [], {}, {"segments": []}])
def test_missing_and_malformed(traffic):
    assert not assess_traffic(traffic, "real", NOW)["all_routes_usable"]


@pytest.mark.parametrize("field,value", [
    ("confidence", .1), ("road_closure", None), ("requested_point", {}),
    ("returned_road", {}), ("current_speed_kmph", float("nan")),
    ("free_flow_speed_kmph", 0), ("duplicate_of", "other")])
def test_segment_quality_blocks_routes_despite_optimistic_summary(field, value):
    traffic = report()
    first = next(iter(traffic["segments"].values()))
    first[field] = value
    view = assess_traffic(traffic, "simulated", NOW)
    assert not view["usable_routes"]  # first segment belongs to both configured routes


def test_missing_route_summary_cannot_hide_closed_configured_road():
    traffic = report("flood_road_closure")
    traffic["routes"] = {}; traffic["summary"]["routes"] = {"invented": "FREE_FLOW"}
    assert assess_traffic(traffic, "simulated", NOW)["blocked_routes"]


def test_workflow_records_routes_without_changing_hazard(tmp_path):
    service = make_service(tmp_path)
    at = parse_timestamp(SIMULATED_AS_OF)
    normal = run_risk_scenario("simulated-high-risk", service, AuditLog(tmp_path / "workflow.jsonl"),
                               include_evidence=True, traffic=report(at=at))
    blocked = run_risk_scenario("simulated-high-risk", service, AuditLog(tmp_path / "workflow.jsonl"),
                                include_evidence=True, traffic=report("flood_road_closure", at))
    assert normal["risk_assessment"]["risk_level"] == blocked["risk_assessment"]["risk_level"]
    assert blocked["traffic_assessment"]["blocked_routes"]
    assert any(r["kind"] == "TRAFFIC_ROUTES" for r in blocked["evidence_layer"]["records"])
    assert any(c["claim_id"] == "C7_EVACUATION_ROUTES_USABLE" for c in blocked["evidence_layer"]["claims"])
    assert not any(d["allowed"] for d in blocked["capability_decisions"] if d["capability"] in REAL_WORLD_CAPABILITIES)
    assert blocked["traffic_evidence"] == report("flood_road_closure", at)


def test_recovery_waits_for_routes_then_resumes(tmp_path):
    record = new_state_record("RECOVERY", "simulated")
    for hour in (74, 76, 78, 80, 82, 84, 86, 88):
        at = START + timedelta(hours=hour)
        evidence, weather, _ = inputs(tmp_path, hour)
        traffic = report("normal_flow" if hour == 88 else "flood_road_closure", at)
        risk = assess_flood_risk(evidence, weather, None, RISK_CFG, clock=lambda: at, traffic=traffic)
        result = evaluate_state(record, evidence, risk, config=CFG, risk_config=RISK_CFG,
                                now=at, weather=weather, traffic=traffic)
        record = result["record"]
        if hour == 86:
            assert result["traffic_hold"] and record["state"] == "RECOVERY"
    assert record["state"] == "NORMAL"


def test_missing_traffic_does_not_block_escalation(tmp_path):
    evidence, weather, risk = inputs(tmp_path, 34)
    result = evaluate_state(new_state_record("NORMAL", "simulated"), evidence, risk,
                            config=CFG, risk_config=RISK_CFG, now=NOW, weather=weather)
    assert result["resulting_state"] == "ALERT"


def test_dashboard_fetches_once_and_reuses_validated_evidence(tmp_path):
    calls = []
    traffic = report(real=True)
    def fetch():
        calls.append(True)
        return copy.deepcopy(traffic)
    dash = dashboard(tmp_path, clean_live_session(), traffic_fetcher=fetch,
                     analysis_loader=lambda: {})
    first, _ = dash.get("real")
    second, _ = dash.get("real")
    assert calls == [True]
    assert first["monitoring"]["traffic"]["status"] == "ROUTES_USABLE"
    assert first["risk"]["supporting_evidence"]["traffic"]["evidence_id"] == first["monitoring"]["traffic"]["assessment"]["evidence_id"]
    assert second["decision_id"] == first["decision_id"]


def test_dashboard_simulation_has_labelled_traffic(tmp_path):
    dash = dashboard(tmp_path)
    doc, _ = dash.get("simulated", scenario="simulated-high-risk")
    assert doc["monitoring"]["traffic"]["is_simulated"] is True
    assert doc["monitoring"]["traffic"]["status"] == "ROUTE_BLOCKED"


def test_evacuations_need_at_least_one_usable_route(tmp_path):
    outcomes = []
    for traffic in (None, report(real=True)):
        service = make_service(tmp_path, clean_live_session())
        service.thresholds = validate_thresholds(TEST_THRESHOLDS)
        result = run_river_workflow(service, AuditLog(tmp_path / "workflow.jsonl"), mode="live", disaster_state="ALERT",
                                    weather=weather_result(0, 0, retrieved_at=NOW, simulated=False),
                                    traffic=traffic)
        outcomes.append(next(d for d in result["capability_decisions"] if d["capability"] == "propose_evacuation_plan"))
    assert outcomes[0]["allowed"] is False
    assert outcomes[0]["reason"] == "TRAFFIC_ROUTES_UNAVAILABLE"
    assert outcomes[1]["allowed"] is True


def test_traffic_audit_failure_revokes_permissions(tmp_path):
    class BrokenTrafficAudit(AuditLog):
        def log(self, run_id, event, **kwargs):
            if event == "traffic_evidence_assessed":
                return False
            return super().log(run_id, event, **kwargs)
    result = run_river_workflow(make_service(tmp_path, clean_live_session()),
        BrokenTrafficAudit(tmp_path / "broken.jsonl"), mode="live", disaster_state="ALERT", traffic=report(real=True))
    assert result["workflow_audit_write_errors"]
    assert not result["real_world_capabilities_pending_human_approval"]


@pytest.mark.parametrize("case", ["missing", "stale", "wrong_scope", "malformed"])
def test_recovery_cannot_finish_with_unusable_traffic(tmp_path, case):
    from tests.test_disaster_state_manager import walk
    record = walk(tmp_path, new_state_record("RECOVERY", "simulated"),
                  [74, 76, 78, 80, 82, 84])[-1]["record"]
    at = START + timedelta(hours=86)
    evidence, weather, _ = inputs(tmp_path, 86)
    traffic = {"missing": None, "stale": report(at=at-timedelta(hours=2)),
               "wrong_scope": report(at=at, real=True), "malformed": []}[case]
    risk = assess_flood_risk(evidence, weather, None, RISK_CFG, clock=lambda: at, traffic=traffic)
    result = evaluate_state(record, evidence, risk, config=CFG, risk_config=RISK_CFG,
                            now=at, weather=weather, traffic=traffic)
    assert result["resulting_state"] == "RECOVERY" and result["traffic_hold"]


def test_cache_expires_when_traffic_becomes_stale(tmp_path):
    elapsed, calls = [0], []
    def fetch():
        calls.append(True)
        return report(real=True)
    dash = dashboard(tmp_path, clean_live_session(), traffic_fetcher=fetch,
                     cache_seconds=7200, monotonic=lambda: elapsed[0], analysis_loader=lambda: {})
    dash.get("real")
    elapsed[0] = 3601
    dash.get("real")
    assert len(calls) == 2
