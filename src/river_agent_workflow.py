"""River Agent workflow: evidence -> conflict check -> reverification -> permissions.

Run from the project root, for example:
    python -m src.river_agent_workflow --mode simulated --scenario conflict-resolves --state ALERT
    python -m src.river_agent_workflow --mode auto --state EMERGENCY

Pipeline (every step deterministic and audited):
1. Evidence: RiverEvidenceService.get_evidence() (live / auto / historical /
   simulated). Conflicts come from the service's ACTUAL comparison of
   readings across sources (cross_source_check); nothing is injected.
2. Conflict policy: evidence_reverification.assess_conflict().
3. Reverification, only if a conflict affects current evidence AND the
   disaster state permits "request_evidence_reverification" (executed via
   capability_control.execute_if_authorized, so it is audited and fails
   closed). It re-obtains the primary source (a new live fetch, or a re-read
   of the file), confirms the conflicting readings are unchanged, and checks
   each one against independent sources (reverify_conflicts).
4. Permissions: capability_control.authorize_with_evidence for each
   requested capability. Real-world capabilities need verified-live, fresh,
   acceptable, non-simulated, conflict-free evidence and are then only
   PERMITTED_PENDING_HUMAN_APPROVAL. Nothing is ever executed here.
5. Risk assessment: risk_assessment.assess_flood_risk on the river evidence,
   the reverification outcome and any weather evidence supplied. It runs
   AFTER the permission decisions and cannot change them; it never sets the
   disaster state (the caller still supplies it). Audited as
   "risk_assessment_completed".
6. Disaster state: disaster_state_manager.evaluate_state proposes the NEXT
   state from the caller's state record. It runs last, cannot change this run's
   decisions (they used the caller's state), and is audited; the caller persists
   the returned record and supplies it next time, when capability_control's
   state gate applies it as usual.

Simulated scenarios are DATA files in data/simulated/ (fabricated, labelled
simulated): they choose which simulated sources are compared, not the result.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from src.audit_log import AuditLog
from src.capability_control import (
    REAL_WORLD_CAPABILITIES,
    DisasterState,
    assess_evidence_for_authorization,
    authorize_with_evidence_and_audit,
    execute_if_authorized,
)
from src.disaster_state_manager import (
    audit_and_finalize,
    evaluate_state,
    failed_result,
    load_state_config,
    load_state_record,
    new_state_record,
    revert_result,
    save_state_record,
)
from src.evidence_layer import build_evidence_layer
from src.evidence_reverification import (
    OUTCOME_FAILED,
    OUTCOME_PERSISTS,
    OUTCOME_RESOLVED,
    assess_conflict,
    record_reverification_request,
    reverify_conflicts,
)
from src.risk_assessment import (
    MODE_UNKNOWN,
    RISK_LEVELS,
    assess_flood_risk,
    assessment_mode_for,
    failed_assessment,
    load_risk_config,
    load_simulated_weather,
)
from src.river_monitoring_agent import load_json_file, load_observations, parse_timestamp
from src.river_service import (
    LABEL_SIMULATED,
    MODE_AUTO,
    MODE_HISTORICAL,
    MODE_LIVE,
    MODE_SIMULATED,
    MODES,
    RiverEvidenceService,
)
from src.weather_agent import WeatherAgent

SIM_DIR = "data/simulated"
# Scenario -> which simulated sources are compared and used for re-checking.
SCENARIO_SOURCES = {
    "no-conflict": {
        "cross_check_paths": [f"{SIM_DIR}/secondary_agrees.csv"],
        "independent_paths": [f"{SIM_DIR}/independent_supports_primary.csv"],
    },
    "conflict-resolves": {
        "cross_check_paths": [f"{SIM_DIR}/secondary_conflicts.csv"],
        "independent_paths": [f"{SIM_DIR}/independent_supports_primary.csv"],
    },
    "conflict-persists": {
        "cross_check_paths": [f"{SIM_DIR}/secondary_conflicts.csv"],
        "independent_paths": [f"{SIM_DIR}/independent_supports_secondary.csv"],
    },
    "reverification-fails": {
        "cross_check_paths": [f"{SIM_DIR}/secondary_conflicts.csv"],
        "independent_paths": [f"{SIM_DIR}/missing_independent_source.csv"],
    },
}
SCENARIOS = tuple(SCENARIO_SOURCES)

# Risk scenarios: fabricated river series + fabricated weather (data/simulated/).
# The files decide the outcome; nothing here sets a risk level.
SIM_WEATHER = f"{SIM_DIR}/weather"
TEST_THRESHOLDS_PATH = "config/river_thresholds.example.json"  # TEST values, not official
RISK_SCENARIOS = {
    "low-rain-valid-river": {"river": f"{SIM_DIR}/river_stable_low.csv",
                             "weather": f"{SIM_WEATHER}/light_rain.json"},
    "heavy-forecast-stable-river": {"river": f"{SIM_DIR}/river_stable_low.csv",
                                    "weather": f"{SIM_WEATHER}/heavy_forecast.json"},
    "rising-river-increasing-rain": {"river": f"{SIM_DIR}/river_rising_below_warning.csv",
                                     "weather": f"{SIM_WEATHER}/heavy_rain_intensifying.json"},
    "stale-river": {"river": f"{SIM_DIR}/river_stable_low.csv",
                    "weather": f"{SIM_WEATHER}/light_rain.json",
                    "as_of": "2026-10-10T20:00:00+00:00"},  # 9 h after the last reading
    "missing-weather": {"river": f"{SIM_DIR}/river_stable_low.csv", "weather": None},
    "conflicting-evidence": {"river": "data/river_levels_simulated.csv",
                             "weather": f"{SIM_WEATHER}/heavy_rain_intensifying.json",
                             **SCENARIO_SOURCES["conflict-persists"]},
    "simulated-high-risk": {"river": f"{SIM_DIR}/river_above_danger.csv",
                            "weather": f"{SIM_WEATHER}/extreme_rain.json"},
    "recovery-after-high-water": {"river": f"{SIM_DIR}/river_recession.csv",
                                  "weather": f"{SIM_WEATHER}/easing_after_event.json"},
}
SIMULATED_DEMO_SCENARIOS = {
    "stable-low-rainfall": {
        "description": "Stable river level with light rainfall.",
        "river": RISK_SCENARIOS["low-rain-valid-river"]["river"],
        "weather": RISK_SCENARIOS["low-rain-valid-river"]["weather"],
    },
    "slowly-rising-river": {
        "description": "River rising below the TEST warning level.",
        "river": RISK_SCENARIOS["rising-river-increasing-rain"]["river"],
        "weather": RISK_SCENARIOS["rising-river-increasing-rain"]["weather"],
    },
    "rapidly-rising-river": {
        "description": "River rising rapidly through the TEST warning level.",
        "river": f"{SIM_DIR}/river_rapid_rise.csv",
        "weather": f"{SIM_WEATHER}/heavy_rain_intensifying.json",
    },
    "heavy-rainfall-delayed-response": {
        "description": "Heavy forecast rainfall while the river remains low and stable.",
        "river": RISK_SCENARIOS["heavy-forecast-stable-river"]["river"],
        "weather": RISK_SCENARIOS["heavy-forecast-stable-river"]["weather"],
    },
    "above-test-warning-level": {
        "description": "River above the TEST warning level and below the danger level.",
        "river": "data/river_levels_simulated.csv",
        "weather": f"{SIM_WEATHER}/light_rain.json",
    },
    "above-test-danger-level": {
        "description": "River above the TEST danger level.",
        "river": RISK_SCENARIOS["simulated-high-risk"]["river"],
        "weather": RISK_SCENARIOS["simulated-high-risk"]["weather"],
    },
    "stale-river-evidence": {
        "description": "River evidence is stale at the scenario evaluation time.",
        **RISK_SCENARIOS["stale-river"],
    },
    "missing-weather-evidence": {
        "description": "Valid river evidence with weather evidence unavailable.",
        **RISK_SCENARIOS["missing-weather"],
    },
    "conflicting-evidence": {
        "description": "Independent sources disagree on the current river level.",
        **RISK_SCENARIOS["conflicting-evidence"],
    },
    "receding-river-recovery": {
        "description": "River level is falling after a high-water event.",
        **RISK_SCENARIOS["recovery-after-high-water"],
    },
}
SIMULATED_DEMO_SCENARIO_NAMES = tuple(SIMULATED_DEMO_SCENARIOS)
DEFAULT_CAPABILITIES = ("read_river", "request_evidence_reverification", "prepare_advisory",
                        "propose_evacuation_plan", "request_human_emergency_authorization")
DEFAULT_AUDIT_PATH = "outputs/audit/river_workflow_audit.jsonl"
SIMULATED_AS_OF = "2026-10-10T12:00:00+00:00"
REVERIFY_CAPABILITY = "request_evidence_reverification"


def _obj(value: Any) -> dict[str, Any]:
    """value if it is a JSON object, else {} (malformed sections read as absent)."""
    return value if isinstance(value, dict) else {}


def _checked_risk(risk: Any) -> dict[str, Any]:
    """Reject engine output that is malformed or claims any authority."""
    if not isinstance(risk, dict) or risk.get("risk_level") not in RISK_LEVELS:
        raise ValueError("risk engine returned a malformed assessment")
    if risk.get("authorizes_actions") is not False or risk.get("assigns_disaster_state") \
            is not False:
        raise ValueError("risk engine output claimed to authorize actions or set a state")
    for key in ("assessment_id", "evidence_quality", "missing_data", "rules_fired",
                "human_review_reasons", "supporting_evidence"):
        if key not in risk:
            raise ValueError(f"risk engine output is missing '{key}'")
    return risk


def read_station_readings(path: Path, station_id: str,
                          reference_time: datetime) -> tuple[dict[str, float] | None, str | None]:
    """{observed_at ISO (UTC): level} for one station up to reference_time, or (None, error)."""
    if path is None or not Path(path).is_file():
        return None, f"source not found: {path}"
    loaded = load_observations(path)
    if loaded["fatal"]:
        return None, f"{path}: " + "; ".join(e["message"] for e in loaded["errors"])
    return ({o["observed_at"].isoformat(): o["river_level_m"] for o in loaded["observations"]
             if o["station_id"] == station_id and o["observed_at"] <= reference_time}, None)


def _primary_path(evidence: dict[str, Any]) -> Path | None:
    live = evidence.get("live_fetch") or {}
    if live.get("snapshot_path"):
        return Path(live["snapshot_path"])
    path = (evidence.get("input_file") or {}).get("path")
    return Path(path) if path else None


def _reverify(service: RiverEvidenceService, audit_log: AuditLog, run_id: str,
              agent_id: str, assessment: dict[str, Any], evidence: dict[str, Any], mode: str,
              as_of: datetime | None, cross_check_paths: list[str] | None,
              independent_paths: list[str], tolerance_m: float) -> dict[str, Any]:
    """Re-obtain the primary source and re-check every current conflict."""
    block: dict[str, Any] = {"status": "FAILED", "outcome": OUTCOME_FAILED, "attempts": 0,
                             "authorization_restricted": True}
    request = record_reverification_request(
        assessment, audit_log, run_id, agent_id,
        source_to_recheck=str(_primary_path(evidence) or evidence.get("source_label")))
    block["request"] = request
    if request["status"] != "REQUESTED":
        block.update(status=request["status"], outcome="UNKNOWN",
                     reason="Reverification request could not be audited.")
        return block
    conflicts = [c for c in (evidence.get("cross_source_check") or {}).get("conflict_details", [])
                 if c.get("affects_current_evidence")]
    block["attempt_log"] = []
    max_attempts = _max_attempts(service)
    for attempt in range(1, max_attempts + 1):
        block["attempts"] = attempt
        started = service.clock()
        outcome = _reverify_once(service, block, conflicts, evidence, mode, as_of,
                                 cross_check_paths, independent_paths, tolerance_m)
        entry = {"attempt": attempt, "started_at": started.isoformat(),
                 "outcome": outcome.get("outcome"),
                 "fresh_evidence_id": block.get("fresh_evidence_id"),
                 "independent_sources": outcome.get("independent_sources", []),
                 "independent_errors": outcome.get("independent_errors", []),
                 "conflicts_remaining": outcome.get("conflicts_remaining"),
                 "error": outcome.get("error")}
        block["attempt_log"].append(entry)
        audit_log.log(run_id, "evidence_reverification_attempt", max_attempts=max_attempts,
                      **entry)
        # Only a failed re-check (source unavailable / unreadable) is retried; a
        # persisting conflict is a definite result for this cycle.
        if outcome.get("outcome") != OUTCOME_FAILED:
            break
    if "exception" in outcome:
        exc_text = outcome["error"]
        block.update(status="FAILED", outcome=OUTCOME_FAILED, error=exc_text,
                     reason=f"Reverification failed after {block['attempts']} attempt(s): "
                            f"{exc_text}")
        audit_log.log(run_id, "evidence_reverification_failed", error=exc_text,
                      attempts=block["attempts"], authorization_restricted=True)
        return block
    result = outcome
    block.update(status="COMPLETED" if result["outcome"] != OUTCOME_FAILED else "FAILED",
                 outcome=result["outcome"], reason=result["reason"],
                 conflicts_checked=result["conflicts_checked"],
                 conflicts_remaining=result["conflicts_remaining"],
                 independent_sources=result["independent_sources"],
                 independent_errors=result["independent_errors"],
                 per_conflict=result["per_conflict"],
                 authorization_restricted=result["outcome"] != OUTCOME_RESOLVED)
    audit_log.log(run_id, "evidence_reverification_completed" if block["status"] == "COMPLETED"
                  else "evidence_reverification_failed",
                  outcome=result["outcome"], conflicts_checked=result["conflicts_checked"],
                  conflicts_remaining=result["conflicts_remaining"],
                  per_conflict=[{k: e[k] for k in ("observed_at", "status")}
                                for e in result["per_conflict"]],
                  independent_sources=result["independent_sources"],
                  independent_errors=result["independent_errors"],
                  fresh_evidence_id=block.get("fresh_evidence_id"),
                  attempts=block["attempts"],
                  authorization_restricted=block["authorization_restricted"])
    return block


def decision_time(service: RiverEvidenceService, mode: str, as_of: datetime | None) -> datetime:
    """The moment decisions are judged at.

    A simulated or historical replay is judged at its replay time ``as_of``, the
    same reference its freshness was computed for; the wall clock would make every
    replayed reading look days old. Every other case (live, auto, or no ``as_of``)
    uses the real clock, so current evidence is never judged at a caller-chosen time.
    The service already refuses ``as_of`` for live and auto.
    """
    if as_of is not None and mode in (MODE_SIMULATED, MODE_HISTORICAL):
        return as_of
    return service.clock()


DEFAULT_REVERIFY_ATTEMPTS = 2
MAX_REVERIFY_ATTEMPTS = 5


def _max_attempts(service: RiverEvidenceService) -> int:
    """Bounded: reverification.max_attempts from the config (1-5, default 2)."""
    value = (service.config.get("reverification") or {}).get("max_attempts",
                                                              DEFAULT_REVERIFY_ATTEMPTS)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= \
            MAX_REVERIFY_ATTEMPTS:
        return DEFAULT_REVERIFY_ATTEMPTS
    return value


def _reverify_once(service: RiverEvidenceService, block: dict[str, Any],
                   conflicts: list[dict[str, Any]], evidence: dict[str, Any], mode: str,
                   as_of: datetime | None, cross_check_paths: list[str] | None,
                   independent_paths: list[str], tolerance_m: float) -> dict[str, Any]:
    """One re-check attempt. Returns reverify_conflicts' result, or a FAILED
    outcome carrying ``exception`` when the primary source could not be re-read."""
    try:
        fresh = service.get_evidence(mode=mode, as_of=as_of, cross_check_paths=cross_check_paths)
        block["fresh_evidence_id"] = fresh.get("evidence_id")
        if fresh.get("status") == "DATA_UNAVAILABLE":
            raise RuntimeError("primary source unavailable on re-check")
        reference = parse_timestamp(fresh["freshness"]["reference_time"])
        station = fresh.get("station_id") or evidence.get("station_id")
        fresh_primary, error = read_station_readings(_primary_path(fresh), station, reference)
        if error:
            raise RuntimeError(f"primary source unreadable on re-check: {error}")
        # Independent means: not the primary file and not a source in the conflict.
        excluded = {str(Path(p).resolve()) for p in
                    [_primary_path(fresh), _primary_path(evidence)]
                    + [c["other_source"] for c in conflicts] if p}
        independent, errors = {}, []
        for raw in independent_paths:
            path = service.resolve_path(raw)
            if path is not None and str(path.resolve()) in excluded:
                errors.append(f"{raw}: not independent (it is the primary or conflicting source)")
                continue
            readings, error = read_station_readings(path, station, reference)
            if error:
                errors.append(error)
            else:
                independent[Path(raw).as_posix()] = readings
        return reverify_conflicts(conflicts, fresh_primary, independent, tolerance_m, errors)
    except Exception as exc:  # any failure keeps the restriction in place
        return {"outcome": OUTCOME_FAILED, "error": str(exc), "exception": True,
                "conflicts_remaining": len(conflicts)}


def run_river_workflow(
    service: RiverEvidenceService,
    audit_log: AuditLog,
    mode: str = MODE_AUTO,
    disaster_state: str = DisasterState.NORMAL.value,
    capabilities: tuple[str, ...] | list[str] = DEFAULT_CAPABILITIES,
    as_of: datetime | None = None,
    cross_check_paths: list[str] | None = None,
    independent_paths: list[str] | None = None,
    agent_id: str = "river_agent",
    run_id: str | None = None,
    scenario: str | None = None,
    weather: dict[str, Any] | None = None,
    risk_config: dict[str, Any] | None = None,
    state_record: dict[str, Any] | None = None,
    state_config: dict[str, Any] | None = None,
    include_evidence: bool = False,
    traffic: dict[str, Any] | None = None,
    llm_orchestrator: Any = None,
    simulation_history: dict | None = None,
) -> dict[str, Any]:
    """Run the full river workflow once. Never raises for evidence problems.

    ``state_record`` is the caller-held disaster-state record (see
    disaster_state_manager); its state must equal ``disaster_state``. Without one,
    a fresh record for ``disaster_state`` is used. The returned
    ``state_evaluation.record`` is what the caller should persist.

    ``weather`` is a WeatherAgent result (or a simulated one from
    risk_assessment.load_simulated_weather); None means no weather evidence.

    ``traffic`` is a TrafficAgent result, validated for age, scope and route quality.
    It supplies operational risk context, gates evacuation planning and the RECOVERY
    exit; missing traffic is never interpreted as usable roads.

    ``include_evidence`` adds copies of the river evidence, weather and traffic used
    (``evidence``, ``weather_evidence``) for display, e.g. the dashboard. They
    are added after every decision and ID is final and change nothing.
    """
    run_id = run_id or uuid.uuid4().hex
    rev_cfg = service.config.get("reverification") or {}
    if independent_paths is None:
        independent_paths = list(rev_cfg.get("simulated_independent_paths" if mode ==
                                             MODE_SIMULATED else "independent_paths", []))
    tolerance = float(rev_cfg.get("tolerance_m", 0.005))
    audit_log.log(run_id, "river_workflow_started", mode=mode, scenario=scenario,
                  disaster_state=str(disaster_state), capabilities=list(capabilities),
                  cross_check_paths=cross_check_paths, independent_paths=independent_paths)

    evidence: dict[str, Any] | None = None
    evidence_error = None
    try:
        evidence = service.get_evidence(mode=mode, as_of=as_of,
                                        cross_check_paths=cross_check_paths)
    except Exception as exc:  # any evidence failure leaves evidence unknown, never usable
        evidence_error = f"{type(exc).__name__}: {exc}"
        audit_log.log(run_id, "river_evidence_failed", error=evidence_error)
    if evidence is not None and not isinstance(evidence, dict):
        evidence_error = f"malformed evidence ({type(evidence).__name__})"
        audit_log.log(run_id, "river_evidence_failed", error=evidence_error)
        evidence = None

    reverification: dict[str, Any] = {"status": "NOT_REQUIRED", "outcome": "NOT_REQUIRED",
                                      "attempts": 0, "authorization_restricted": True}
    conflict_assessment = None
    if evidence is not None:
        ds = _obj(evidence.get("decision_support"))
        cross = _obj(evidence.get("cross_source_check"))
        try:
            conflict_assessment = assess_conflict(cross, ds.get("current_evidence_usable") is True)
        except ValueError as exc:  # malformed conflict count: restricted, nothing re-checked
            conflict_assessment = {"status": "EVIDENCE_MALFORMED", "trigger": None,
                                   "authorization_restricted": True,
                                   "current_evidence_usable": False, "reason": str(exc)}
            audit_log.log(run_id, "conflict_assessment_failed", error=str(exc),
                          authorization_restricted=True)
        reverification["authorization_restricted"] = conflict_assessment[
            "authorization_restricted"]
        if conflict_assessment["status"] == "REVERIFICATION_REQUIRED":
            decision, outcome = execute_if_authorized(
                disaster_state, REVERIFY_CAPABILITY, agent_id, audit_log, run_id,
                lambda: _reverify(service, audit_log, run_id, agent_id, conflict_assessment,
                                  evidence, mode, as_of, cross_check_paths,
                                  independent_paths, tolerance))
            if outcome is None:
                reverification = {
                    "status": "NOT_AUTHORIZED", "outcome": "NOT_AUTHORIZED", "attempts": 0,
                    "authorization_restricted": True,
                    "reason": (f"{REVERIFY_CAPABILITY} not allowed in state "
                               f"{decision['state']} ({decision['reason']}"
                               + ("" if decision.get("audit_written", True)
                                  else ", decision could not be audited") + ")."),
                }
            else:
                reverification = outcome
            reverification["authorization_decision"] = {
                k: decision[k] for k in ("allowed", "state", "reason", "audit_written")}

    decided_at = decision_time(service, mode, as_of)
    from src.traffic_integration import assess_traffic
    traffic_view = assess_traffic(traffic, assessment_mode_for(evidence), decided_at)
    if not audit_log.log(run_id, "traffic_evidence_assessed", **traffic_view):
        audit_log.write_errors.append("TRAFFIC_AUDIT_WRITE_FAILED")
    evidence_assessment = assess_evidence_for_authorization(evidence, reverification)
    if evidence_error:
        evidence_assessment["error"] = evidence_error
    # The gate recomputes eligibility from the evidence itself; evidence_assessment
    # is passed only so a disagreement can add a denial.
    decisions = [authorize_with_evidence_and_audit(disaster_state, cap, agent_id,
                                                   evidence_assessment, audit_log, run_id,
                                                   evidence=evidence,
                                                   reverification=reverification,
                                                   now=decided_at)
                 for cap in capabilities]
    for decision in decisions:
        if decision["capability"] == "propose_evacuation_plan" and decision["allowed"] and not traffic_view["usable_routes"]:
            decision.update(allowed=False, reason="TRAFFIC_ROUTES_UNAVAILABLE",
                            human_approval_required=False,
                            evidence_reasons=decision.get("evidence_reasons", []) + traffic_view["reasons"])
            audit_log.log(run_id, "capability_denied_by_traffic", capability=decision["capability"],
                          evidence_id=traffic_view["evidence_id"], reasons=traffic_view["reasons"])
    real_world_allowed = [d["capability"] for d in decisions
                          if d["allowed"] and d["capability"] in REAL_WORLD_CAPABILITIES]
    # The system never self-authorizes: at best an action may go to a human.
    real_world_authorization = ("HUMAN_AUTHORIZATION_REQUIRED" if real_world_allowed
                                else "RESTRICTED")

    is_simulated = bool(evidence) and evidence.get("source_label") == LABEL_SIMULATED
    freshness = _obj(_obj(evidence).get("freshness")).get("status", "UNKNOWN")
    recent = _obj(_obj(_obj(evidence).get("data_quality")).get("recent_quality")).get(
        "status", "UNKNOWN")
    cross = _obj(_obj(evidence).get("cross_source_check"))
    # The gate's validated count; None means malformed, which is never "cleared".
    initial_conflicts = evidence_assessment.get("conflicts_affecting_current_evidence", 0) \
        if evidence is not None else 0
    # Cleared only as the gate verified it (a RESOLVED label alone is not enough).
    conflict_cleared = initial_conflicts == 0 or (
        initial_conflicts is not None and reverification["outcome"] == OUTCOME_RESOLVED
        and not evidence_assessment.get("reverification_problem"))
    simulation_baseline_usable = (bool(evidence) and freshness == "FRESH"
                                  and recent == "ACCEPTABLE"
                                  and evidence.get("status") != "DATA_UNAVAILABLE")
    simulation_evidence_eligible = is_simulated and simulation_baseline_usable and conflict_cleared
    ds = _obj(_obj(evidence).get("decision_support"))

    result: dict[str, Any] = {
        "run_id": run_id,
        "traffic_assessment": traffic_view,
        "mode": mode.upper(),
        "scenario": scenario,
        "disaster_state": str(getattr(disaster_state, "value", disaster_state)),
        "station": (evidence or {}).get("station_id"),
        "source_label": (evidence or {}).get("source_label"),
        "service_evidence_id": (evidence or {}).get("evidence_id"),
        "evidence_error": evidence_error,
        "observed_at": ds.get("last_known_observed_at"),
        # A level is handed out as current only when the evidence is eligible.
        "river_level_m": ds.get("last_known_level_m") if evidence_assessment["eligible"] else None,
        "simulated_river_level_m": (ds.get("last_known_level_m")
                                    if simulation_evidence_eligible else None),
        "evidence_freshness": freshness,
        "evidence_quality": recent,
        "source_verified": _obj(_obj(evidence).get("data_quality")).get(
            "is_verified_live") is True,
        "cross_source_check": {k: cross.get(k) for k in (
            "status", "compared_with", "overlapping_timestamps", "conflicts",
            "conflicts_affecting_current_evidence", "examples")},
        "conflict_assessment": conflict_assessment,
        "initial_conflicts": initial_conflicts,
        "reverification": reverification,
        "conflicts_remaining": (0 if conflict_cleared
                                else reverification.get("conflicts_remaining",
                                                        initial_conflicts)),
        "evidence_input_problems": evidence_assessment.get("input_problems", []),
        "evidence_assessment": evidence_assessment,
        "capability_decisions": decisions,
        "service_current_evidence_usable": bool(ds.get("current_evidence_usable")),
        "current_evidence_usable": evidence_assessment["eligible"],
        "simulation_baseline_usable": simulation_baseline_usable if is_simulated else None,
        "simulation_evidence_eligible": simulation_evidence_eligible,
        "simulation_permission": (None if not is_simulated else
                                  "SIMULATION_ALLOWED" if simulation_evidence_eligible
                                  else "SIMULATION_RESTRICTED"),
        "current_river_condition": ("ASSESSED_LIVE" if evidence_assessment["eligible"]
                                    else "ASSESSED_SIMULATED" if simulation_evidence_eligible
                                    else "UNKNOWN"),
        "real_world_authorization": real_world_authorization,
        "authorization": real_world_authorization,
        "real_world_capabilities_pending_human_approval": real_world_allowed,
        "service_reasons_not_usable": ds.get("reasons_not_usable", []),
        "service_audit": _obj(_obj(evidence).get("audit")),
        "workflow_audit_log_path": str(audit_log.path) if audit_log.path else None,
    }
    result["reason"] = (
        "Verified, fresh, conflict-free live evidence: real-world capabilities may be put to a "
        "human for approval." if real_world_allowed else
        "Simulated evidence passed simulation checks; it never authorizes real-world action."
        if simulation_evidence_eligible else
        "Real-world capabilities restricted: " + ", ".join(evidence_assessment["reasons"]) + ".")
    # Risk assessment: after, and independent of, the permission decisions above. It
    # works on copies, so it cannot alter the evidence, reverification or decisions.
    risk_cfg = None
    try:
        risk_cfg = risk_config if risk_config is not None else load_risk_config()
        risk = _checked_risk(assess_flood_risk(
            copy.deepcopy(evidence), copy.deepcopy(weather), copy.deepcopy(reverification),
            risk_cfg, clock=lambda: decided_at, traffic=copy.deepcopy(traffic)))
    except Exception as exc:  # the engine failing must never look like low risk
        risk = failed_assessment(f"{type(exc).__name__}: {exc}",
                                 assessment_mode_for(evidence) if evidence else MODE_UNKNOWN,
                                 clock=lambda: decided_at)
        audit_log.log(run_id, "risk_assessment_failed", error=risk["error"],
                      risk_level=risk["risk_level"], authorizes_actions=False)
    risk["audit_written"] = audit_log.log(
        run_id, "risk_assessment_completed", assessment_id=risk["assessment_id"],
        risk_level=risk["risk_level"], hazard_indicated=risk["hazard_indicated"],
        assessment_mode=risk["assessment_mode"],
        confidence=risk["evidence_quality"].get("confidence"),
        rules_fired=risk["rules_fired"], requires_human_review=risk["requires_human_review"],
        human_review_reasons=risk["human_review_reasons"],
        missing_data=[m["item"] for m in risk["missing_data"]],
        service_evidence_id=result["service_evidence_id"],
        weather_retrieved_at=(risk["supporting_evidence"].get("weather") or {}).get(
            "retrieved_at"),
        authorizes_actions=False)
    if not risk["audit_written"]:
        risk["requires_human_review"] = True
        risk["human_review_reasons"] = risk["human_review_reasons"] + ["AUDIT_WRITE_FAILED"]
    result["risk_assessment"] = risk
    result["risk_assessment_id"] = risk["assessment_id"]

    # Evidence layer: structured records, validation and claim traceability. It
    # can only DENY: a real-world permission the gate allowed is withdrawn if
    # the layer finds the evidence insufficient (or cannot audit its findings).
    try:
        layer = build_evidence_layer(
            copy.deepcopy(evidence), copy.deepcopy(weather), copy.deepcopy(reverification),
            copy.deepcopy(evidence_assessment), copy.deepcopy(risk),
            dict(service.config.get("station") or {}),
            (service.config.get("simulated") or {}).get("station_id"),
            decided_at, audit_log, run_id, traffic=copy.deepcopy(traffic))
    except Exception as exc:  # a broken layer never leaves a permission standing
        layer = {"layer": "EvidenceLayer", "error": f"{type(exc).__name__}: {exc}",
                 "records": [], "claims": [], "real_world_evidence_sufficient": False,
                 "deny_reasons": ["EVIDENCE_LAYER_FAILED"], "audit_complete": False}
        audit_log.log(run_id, "evidence_layer_failed", error=layer["error"])
    result["evidence_layer"] = layer
    if not layer["real_world_evidence_sufficient"]:
        for d in decisions:
            if d["allowed"] and d["capability"] in REAL_WORLD_CAPABILITIES:
                d.update(allowed=False, reason="EVIDENCE_LAYER_INSUFFICIENT",
                         human_approval_required=False,
                         evidence_reasons=list(d.get("evidence_reasons") or [])
                         + layer["deny_reasons"])
                audit_log.log(run_id, "capability_denied_by_evidence_layer",
                              capability=d["capability"], deny_reasons=layer["deny_reasons"],
                              disaster_state=str(getattr(disaster_state, "value",
                                                         disaster_state)))
        real_world_allowed = [d["capability"] for d in decisions
                              if d["allowed"] and d["capability"] in REAL_WORLD_CAPABILITIES]
        real_world_authorization = ("HUMAN_AUTHORIZATION_REQUIRED" if real_world_allowed
                                    else "RESTRICTED")
        result["real_world_authorization"] = result["authorization"] = real_world_authorization
        result["real_world_capabilities_pending_human_approval"] = real_world_allowed

    # Disaster state: last, on copies; it proposes the NEXT state and cannot change
    # the decisions above, which were made with the caller's state.
    state_now = decided_at
    state_value = str(getattr(disaster_state, "value", disaster_state))
    record_in = state_record
    try:
        state_cfg = state_config if state_config is not None else load_state_config()
        if record_in is None:
            record_in = new_state_record(state_value, "simulated" if mode == MODE_SIMULATED
                                         else "historical" if mode == MODE_HISTORICAL
                                         else "real")
        if not isinstance(record_in, dict) or record_in.get("state") != state_value:
            state_result = failed_result(record_in, state_now, "STATE_RECORD_MISMATCH: the "
                                         "record's state differs from disaster_state")
        elif risk_cfg is None:
            state_result = failed_result(record_in, state_now, "RISK_CONFIG_UNAVAILABLE")
        else:
            state_result = evaluate_state(
                copy.deepcopy(record_in), copy.deepcopy(evidence), copy.deepcopy(risk),
                config=state_cfg, risk_config=risk_cfg, now=state_now,
                weather=copy.deepcopy(weather), reverification=copy.deepcopy(reverification),
                traffic=copy.deepcopy(traffic))
    except Exception as exc:  # bad config or record: fail closed, state unchanged
        state_result = failed_result(record_in, state_now, f"{type(exc).__name__}: {exc}")
    state_result = audit_and_finalize(state_result, record_in, audit_log, run_id)
    result["state_evaluation"] = state_result
    result["state_decision_id"] = state_result["state_decision_id"]

    from src.trust_score import compute_trust_score
    if mode == MODE_SIMULATED and isinstance(weather,dict) and weather.get("exercise_offline"):
        result["sensor_offline"] = True
    if simulation_history:
        result["validation_history"] = simulation_history
    result["trust"] = compute_trust_score(result, now=decided_at)
    if not audit_log.log(run_id, "trust_score_computed", trust=result["trust"]):
        audit_log.write_errors.append("TRUST_AUDIT_WRITE_FAILED")

    stable = {k: v for k, v in result.items()
              if k not in ("run_id", "service_audit", "workflow_audit_log_path",
                           "risk_assessment", "state_evaluation", "evidence_layer")}
    stable["capability_decisions"] = [{k: v for k, v in d.items() if k != "audit_written"}
                                      for d in decisions]
    result["decision_id"] = hashlib.sha256(json.dumps(
        stable, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    audit_log.log(run_id, "river_workflow_completed", scenario=scenario, mode=mode,
                  decision_id=result["decision_id"],
                  service_evidence_id=result["service_evidence_id"],
                  risk_assessment_id=result["risk_assessment_id"],
                  risk_level=result["risk_assessment"]["risk_level"],
                  state_outcome=state_result["outcome"],
                  resulting_state=state_result["resulting_state"],
                  evidence_reasons=evidence_assessment["reasons"],
                  reverification_outcome=reverification["outcome"],
                  real_world_authorization=real_world_authorization,
                  capabilities_allowed=[d["capability"] for d in decisions if d["allowed"]],
                  capabilities_denied=[d["capability"] for d in decisions if not d["allowed"]])
    from src.llm_orchestrator import review_workflow
    result["llm"] = review_workflow(result, audit_log, llm_orchestrator)
    result["workflow_audit_events_written"] = audit_log.events_written
    result["workflow_audit_write_errors"] = list(audit_log.write_errors)
    if audit_log.write_errors:
        from src.trust_score import unavailable
        result["trust"] = unavailable("WORKFLOW_AUDIT_INCOMPLETE")
        from src.llm_orchestrator import empty_result
        result["llm"] = empty_result("AUDIT_FAILED", "Workflow audit is incomplete; LLM review is unavailable.")
        # An incomplete audit trail never leaves a real-world permission standing,
        # neither in the summary nor in the individual decisions.
        result["real_world_authorization"] = result["authorization"] = "RESTRICTED"
        result["real_world_capabilities_pending_human_approval"] = []
        for d in decisions:
            if d["allowed"] and d["capability"] in REAL_WORLD_CAPABILITIES:
                d.update(allowed=False, reason="AUDIT_TRAIL_INCOMPLETE",
                         human_approval_required=False)
        # Nor a state change: the record goes back to what the caller supplied.
        revert_result(state_result, record_in, "AUDIT_TRAIL_INCOMPLETE")
    if include_evidence:  # display copies only; added after everything is decided
        result["evidence"] = copy.deepcopy(evidence)
        result["weather_evidence"] = copy.deepcopy(weather)
        result["traffic_evidence"] = copy.deepcopy(traffic)
    return result


def run_simulated_scenario(
    scenario: str,
    service: RiverEvidenceService,
    audit_log: AuditLog,
    run_id: str | None = None,
    as_of: datetime | None = None,
    disaster_state: str = DisasterState.NORMAL.value,
    capabilities: tuple[str, ...] | list[str] = DEFAULT_CAPABILITIES,
    weather: dict[str, Any] | None = None,
    risk_config: dict[str, Any] | None = None,
    state_record: dict[str, Any] | None = None,
    traffic: dict[str, Any] | None = None,
    llm_orchestrator: Any = None,
) -> dict[str, Any]:
    """Simulated workflow whose scenario selects the simulated SOURCE FILES compared.

    ``as_of`` defaults to SIMULATED_AS_OF, as on the command line: the fabricated
    files describe 2026-10-10, so the wall clock would grade them all STALE.
    """
    if scenario not in SCENARIO_SOURCES:
        raise ValueError(f"scenario must be one of {', '.join(SCENARIOS)}")
    from src.traffic_integration import scenario_traffic
    sources = SCENARIO_SOURCES[scenario]
    if as_of is None:
        as_of = parse_timestamp(SIMULATED_AS_OF)
    return run_river_workflow(service, audit_log, mode=MODE_SIMULATED,
                              disaster_state=disaster_state, capabilities=capabilities,
                              as_of=as_of, cross_check_paths=sources["cross_check_paths"],
                              independent_paths=sources["independent_paths"],
                              run_id=run_id, scenario=scenario, weather=weather,
                              risk_config=risk_config, state_record=state_record,
                              traffic=traffic if traffic is not None else scenario_traffic(scenario, as_of),
                              llm_orchestrator=llm_orchestrator)


def run_risk_scenario(
    scenario: str,
    service: RiverEvidenceService,
    audit_log: AuditLog,
    run_id: str | None = None,
    disaster_state: str = DisasterState.NORMAL.value,
    capabilities: tuple[str, ...] | list[str] = DEFAULT_CAPABILITIES,
    risk_config: dict[str, Any] | None = None,
    state_record: dict[str, Any] | None = None,
    include_evidence: bool = False,
    traffic: dict[str, Any] | None = None,
    llm_orchestrator: Any = None,
) -> dict[str, Any]:
    """Simulated workflow for one risk scenario (fabricated river + weather files).

    The service config is copied with the scenario's simulated river file and
    the TEST thresholds for the simulated station; the original is unchanged.
    """
    from src.traffic_integration import scenario_traffic
    if scenario in RISK_SCENARIOS:
        spec = RISK_SCENARIOS[scenario]
    elif scenario in SIMULATED_DEMO_SCENARIOS:
        spec = SIMULATED_DEMO_SCENARIOS[scenario]
    else:
        allowed = (*RISK_SCENARIOS, *SIMULATED_DEMO_SCENARIOS)
        raise ValueError(f"risk scenario must be one of {', '.join(allowed)}")
    config = json.loads(json.dumps(service.config))
    config["simulated"] = {**(config.get("simulated") or {}), "path": spec["river"],
                           "cross_check_paths": []}
    config["thresholds_path"] = TEST_THRESHOLDS_PATH
    scenario_service = RiverEvidenceService(config, base_dir=service.base_dir,
                                            session=service.session, sleep=service.sleep,
                                            clock=service.clock)
    as_of = parse_timestamp(spec.get("as_of", SIMULATED_AS_OF))
    weather = (load_simulated_weather(service.resolve_path(spec["weather"]),
                                      retrieved_at=as_of if "as_of" in spec else None)
               if spec["weather"] else None)
    return run_river_workflow(scenario_service, audit_log, mode=MODE_SIMULATED,
                              disaster_state=disaster_state, capabilities=capabilities,
                              as_of=as_of, cross_check_paths=spec.get("cross_check_paths"),
                              independent_paths=spec.get("independent_paths", []),
                              run_id=run_id, scenario=scenario, weather=weather,
                              risk_config=risk_config, state_record=state_record,
                              include_evidence=include_evidence,
                              traffic=traffic if traffic is not None else scenario_traffic(scenario, as_of),
                              llm_orchestrator=llm_orchestrator)


def _load_weather_option(value: str | None,
                         service: RiverEvidenceService) -> dict[str, Any] | None:
    """--weather: none (default), live (Weather Agent, past_days=1) or a file path."""
    if value in (None, "none"):
        return None
    if value == "live":
        return WeatherAgent(past_days=1).run()
    path = service.resolve_path(value)
    doc = load_json_file(path, "Weather")
    if isinstance(doc, dict) and doc.get("simulated") is True:
        return load_simulated_weather(path)
    # A saved weather_live_*.json sample wraps the result.
    return doc.get("result") if isinstance(doc, dict) and "result" in doc else doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the River Agent workflow once.")
    parser.add_argument("--mode", choices=MODES, default=MODE_SIMULATED)
    parser.add_argument("--scenario", choices=SCENARIOS, default=None,
                        help="Simulated mode only: which simulated sources to compare "
                             "(default conflict-resolves).")
    parser.add_argument("--state", default=None,
                        help="Current disaster state: NORMAL (default), ALERT, EMERGENCY or "
                             "RECOVERY. Taken from --state-file when that file exists.")
    parser.add_argument("--state-file", default=None,
                        help="Disaster-state record (JSON). Read if it exists; the updated "
                             "record is written back after a fully audited run.")
    parser.add_argument("--risk-scenario", choices=tuple(RISK_SCENARIOS), default=None,
                        help="Simulated mode only: run a risk scenario (fabricated river "
                             "and weather files).")
    parser.add_argument("--weather", default=None,
                        help="Weather evidence for the risk assessment: none (default), "
                             "live (calls Open-Meteo), or a weather JSON file.")
    parser.add_argument("--llm", action="store_true", help="Enable bounded LLM reviews using config/llm_agents.json and environment settings.")
    parser.add_argument("--traffic", default="auto",
                        help="auto (live for live/auto, fabricated in simulations), none, live, or saved traffic JSON")
    parser.add_argument("--capability", action="append", default=None,
                        help="Capability to request (repeatable). Default: a standard set.")
    parser.add_argument("--config", default=None, help="Optional river_agent.json path")
    parser.add_argument("--audit", default=DEFAULT_AUDIT_PATH)
    parser.add_argument("--as-of", default=None,
                        help="Replay time for simulated/historical modes "
                             "(simulated default 2026-10-10T12:00:00+00:00).")
    args = parser.parse_args(argv)
    if args.llm:
        import os
        from src.llm_env import load_llm_key
        load_llm_key()
        os.environ["FLOOD_LLM_ENABLED"] = "1"
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if (args.scenario or args.risk_scenario) and args.mode != MODE_SIMULATED:
        parser.error("--scenario/--risk-scenario are only valid with --mode simulated")
    if args.scenario and args.risk_scenario:
        parser.error("use either --scenario or --risk-scenario, not both")
    as_of = None
    as_of_text = args.as_of or (SIMULATED_AS_OF if args.mode == MODE_SIMULATED else None)
    if as_of_text:
        if args.mode in (MODE_LIVE, MODE_AUTO):
            parser.error("--as-of cannot be used with live/auto modes")
        as_of = parse_timestamp(as_of_text)
        if as_of is None:
            parser.error("--as-of must be a timezone-aware ISO 8601 time")
    capabilities = tuple(args.capability) if args.capability else DEFAULT_CAPABILITIES
    try:
        service = (RiverEvidenceService.from_file(args.config) if args.config
                   else RiverEvidenceService.from_file())
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    audit = AuditLog(service.resolve_path(args.audit), component="river_workflow")
    state_path = service.resolve_path(args.state_file) if args.state_file else None
    try:
        risk_config = load_risk_config()
        weather = _load_weather_option(args.weather, service)
        from src.traffic_integration import live_traffic
        traffic = None
        if args.traffic == "live" or (args.traffic == "auto" and args.mode in (MODE_LIVE, MODE_AUTO)):
            traffic = live_traffic()
        elif args.traffic == "none":
            traffic = {"status": "DATA_UNAVAILABLE"}
        elif args.traffic != "auto":
            traffic = load_json_file(service.resolve_path(args.traffic), "Traffic")
            if isinstance(traffic, dict) and "result" in traffic:
                traffic = traffic["result"]
        record = load_state_record(state_path) if state_path and state_path.is_file() \
            else None
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if record is not None and args.state and args.state != record["state"]:
        print(f"Error: --state {args.state} contradicts the state file ({record['state']}).",
              file=sys.stderr)
        return 2
    args.state = record["state"] if record is not None else (args.state
                                                             or DisasterState.NORMAL.value)
    if args.risk_scenario:
        result = run_risk_scenario(args.risk_scenario, service, audit,
                                   disaster_state=args.state, capabilities=capabilities,
                                   risk_config=risk_config, state_record=record, traffic=traffic)
    elif args.mode == MODE_SIMULATED:
        result = run_simulated_scenario(args.scenario or "conflict-resolves", service, audit,
                                        as_of=as_of, disaster_state=args.state,
                                        capabilities=capabilities, weather=weather,
                                        risk_config=risk_config, state_record=record, traffic=traffic)
    else:
        result = run_river_workflow(service, audit, mode=args.mode,
                                    disaster_state=args.state, capabilities=capabilities,
                                    as_of=as_of, weather=weather, risk_config=risk_config,
                                    state_record=record, traffic=traffic)
    state = result["state_evaluation"]
    if state_path and state.get("record") is not None and state["outcome"] != "EVALUATION_FAILED" \
            and not result["workflow_audit_write_errors"]:
        save_state_record(state["record"], state_path)
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    if result["workflow_audit_write_errors"]:
        return 2
    return 1 if result["evidence_error"] or result["source_label"] in (None, "LIVE_UNAVAILABLE") \
        else 0


if __name__ == "__main__":
    raise SystemExit(main())
