"""Traffic evidence shared by risk, state, permissions and the dashboard.

Route availability is operational context, not a flood-hazard measurement.
Retrieval age is a proxy: TomTom does not supply an observation timestamp.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from datetime import datetime
from typing import Any

from src.river_monitoring_agent import parse_timestamp
from src.traffic_agent import (
    TrafficAgent, load_config, make_source, assess_route, classify_speed_ratio,
    SOURCE_TYPE_LIVE, SOURCE_TYPE_SIMULATED,
)


def simulated_traffic(scenario: str, at: datetime) -> dict:
    """Re-time fabricated source inputs, then run the normal TrafficAgent parser."""
    config = load_config()
    source = make_source("simulated", config, scenario)
    source.retrieved_at = at
    result = TrafficAgent(source, config, clock=lambda: at).run()
    result["simulation_reference_time"] = at.isoformat()
    return result


def scenario_traffic(scenario: str, at: datetime) -> dict:
    name = ("flood_road_closure" if scenario in (
        "simulated-high-risk", "emergency", "EMERGENCY", "rapidly-rising") else
        "evacuation_congestion" if scenario in (
        "rising-river-increasing-rain", "alert", "ALERT", "slowly-rising") else "normal_flow")
    return simulated_traffic(name, at)


def live_traffic() -> dict:
    try:
        from src.tomtom import cached_feed
        return cached_feed()
    except Exception:
        # Never copy exception text that might contain provider credentials.
        return {"status": "DATA_UNAVAILABLE", "mode": "live", "is_simulated": False,
                "source_type": SOURCE_TYPE_LIVE, "errors": [{"code": "TRAFFIC_FETCH_FAILED"}]}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _assess_traffic(report: Any, scope: str, now: datetime) -> dict:
    config = load_config()
    max_age = config.get("max_age_hours", 1.0)
    view = {"status": "UNAVAILABLE", "source": None, "is_simulated": None,
            "retrieved_at": None, "age_hours": None, "max_age_hours": max_age,
            "routes": {}, "usable_routes": [], "blocked_routes": [],
            "all_routes_usable": False, "reasons": [], "evidence_id": None}
    if not isinstance(report, dict):
        view["reasons"] = ["TRAFFIC_MISSING"]
        return view
    view.update(source=report.get("source"), retrieved_at=report.get("retrieved_at"))
    simulated = (report.get("is_simulated") is True or report.get("mode") == "simulated"
                 or report.get("source_type") == SOURCE_TYPE_SIMULATED)
    view["is_simulated"] = simulated
    canonical = {k: report.get(k) for k in ("mode", "is_simulated", "source_type",
                                           "retrieved_at", "segments", "incidents")}
    view["evidence_id"] = "traffic-" + hashlib.sha256(json.dumps(
        canonical, sort_keys=True, default=str).encode()).hexdigest()[:24]
    expected = ("simulated", True, SOURCE_TYPE_SIMULATED) if simulated else (
        "live", False, SOURCE_TYPE_LIVE)
    if tuple(report.get(k) for k in ("mode", "is_simulated", "source_type")) != expected:
        view["reasons"].append("TRAFFIC_LABEL_MISMATCH")
    if scope not in ("real", "simulated") or simulated != (scope == "simulated"):
        view["reasons"].append("TRAFFIC_SCOPE_MISMATCH")
    at = parse_timestamp(report.get("retrieved_at")) if isinstance(report.get("retrieved_at"), str) else None
    if at is None:
        view["reasons"].append("TRAFFIC_TIMESTAMP_MISSING")
    else:
        age = (now - at).total_seconds() / 3600
        view["age_hours"] = round(age, 6)
        if age < -5 / 60:
            view["reasons"].append("TRAFFIC_FUTURE_TIMESTAMP")
        elif age > max_age:
            view["reasons"].append("TRAFFIC_STALE")
    errors = report.get("errors") if isinstance(report.get("errors"), list) else []
    provider_codes = sorted({e["code"] for e in errors if isinstance(e, dict)
                             and isinstance(e.get("code"), str)})
    if report.get("status") not in ("OK", "PARTIAL"):
        view["reasons"] += ["TRAFFIC_UNAVAILABLE"] + provider_codes
    if view["reasons"]:
        return view
    if report.get("provider_feed"):
        if report.get("incidents",{}).get("status")!="OK":
            view["reasons"].append("INCIDENTS_UNAVAILABLE")
        if any(s.get("incident_hold") for s in report.get("segments",{}).values()):
            view["reasons"].append("NEARBY_INCIDENT_REQUIRES_REVIEW")
    segments = {}
    supplied = report.get("segments") if isinstance(report.get("segments"), dict) else {}
    for spec in config["segments"]:
        raw = supplied.get(spec["id"])
        seg = copy.deepcopy(raw) if isinstance(raw, dict) else {}
        seg.update(id=spec["id"], condition="UNKNOWN", low_confidence=True)
        point = seg.get("requested_point") or {}
        road = seg.get("returned_road") or {}
        confidence, distance = seg.get("confidence"), road.get("match_distance_m") if isinstance(road, dict) else None
        speed, free = seg.get("current_speed_kmph"), seg.get("free_flow_speed_kmph")
        valid = (seg.get("status") == "AVAILABLE" and isinstance(point, dict)
                 and point == {k: spec[k] for k in ("latitude", "longitude")}
                 and _number(confidence) and config["min_confidence"] <= confidence <= 1
                 and _number(distance) and 0 <= distance <= config["max_match_distance_m"]
                 and not seg.get("duplicate_of") and isinstance(seg.get("road_closure"), bool)
                 and _number(speed) and speed >= 0 and _number(free) and free > 0)
        if report.get("provider_feed"):
            valid = valid and seg.get("usable_flow") is True
            if not seg.get("road_closure") and (report.get("incidents",{}).get("status")!="OK"
                    or seg.get("incident_hold")):
                valid=False
        if valid:
            seg["condition"] = "CLOSED" if seg["road_closure"] else classify_speed_ratio(
                speed / free, config["congestion_thresholds"])
            seg["low_confidence"] = False
        segments[spec["id"]] = seg
    # Rebuild route membership and conditions from configured segments, not summary labels.
    for route in config["routes"]:
        condition = assess_route(route, segments)["condition"]
        view["routes"][route["id"]] = condition
        if condition in ("FREE_FLOW", "MODERATE"):
            view["usable_routes"].append(route["id"])
        if condition == "BLOCKED":
            view["blocked_routes"].append(route["id"])
    if report.get("provider_feed"):
        coverage={}
        for route in config["routes"]:
            verified=[segments[i]["confidence"] for i in route["segments"] if not segments[i]["low_confidence"]]
            coverage[route["id"]]=dict(verified=len(verified),total=len(route["segments"]),
                min_confidence=min(verified) if len(verified)==len(route["segments"]) else None)
        view["coverage"]=coverage
    view["all_routes_usable"] = bool(view["routes"]) and len(view["usable_routes"]) == len(view["routes"])
    view["status"] = ("ROUTES_USABLE" if view["all_routes_usable"] else
                      "ROUTE_BLOCKED" if view["blocked_routes"] else "ROUTES_UNCERTAIN")
    if not view["all_routes_usable"]:
        view["reasons"] += ["TRAFFIC_" + view["status"]] + provider_codes
    return view


def assess_traffic(report: Any, scope: str, now: datetime) -> dict:
    try:
        return _assess_traffic(report, scope, now)
    except Exception:
        return {"status": "UNAVAILABLE", "source": None, "is_simulated": None,
                "retrieved_at": None, "age_hours": None, "max_age_hours": None,
                "routes": {}, "usable_routes": [], "blocked_routes": [],
                "all_routes_usable": False, "reasons": ["TRAFFIC_MALFORMED"], "evidence_id": None}


def publish_traffic(doc,report,now):
    """Attach the latest traffic-only assessment without rerunning the river workflow."""
    from collections import Counter
    from src.evidence_layer import append_traffic
    from src.trust_score import _agent, combine_scores
    view=assess_traffic(report,"real",now)
    layer=doc["evidence_layer"]
    records=[r for r in layer["records"] if r.get("kind")!="TRAFFIC_ROUTES"]
    claims=[c for c in layer["claims"] if c.get("claim_id")!="C7_EVACUATION_ROUTES_USABLE"]
    append_traffic(view,records,claims)
    current=records[-1]
    current["incident_status"]=report.get("incidents",{}).get("status","Unavailable")
    current["usable_flow"]=report.get("summary",{}).get("usable_flow",0)
    layer.update(records=records,claims=claims)
    layer["summary"]=dict(records_by_class=dict(Counter(r["evidence_class"] for r in records)),
        claims_by_status=dict(Counter(c["status"] for c in claims)),
        invalid_records=[r["evidence_id"] for r in records if r["validation"]["status"]=="INVALID"])
    trust=doc["trust"]
    cfg=trust["configuration"]
    agents=trust["agents"]
    score=_agent("traffic",current,{"traffic_assessment":view},"real",now,cfg)
    score["weight"]=cfg["agent_weights"]["traffic"]
    score["contribution"]=round(score["score"]*score["weight"],4)
    agents["traffic"]=score
    trust.update(combine_scores(agents,layer,trust["scope"],now,cfg))
    if trust.get("previous") is not None:
        trust["change"]=round(trust["score"]-trust["previous"],2)
    doc["monitoring"]["traffic"]=dict(status=view["status"],source=view["source"],is_simulated=False,
        retrieved_at=view["retrieved_at"],reasons=view["reasons"],assessment=view,
        summary={**report.get("summary",{}),"routes":view["routes"]})
    doc["tomtom"]={k:report.get(k) for k in ("provider_status","retrieved_at","reserved_24h","budget_24h")}
    doc["tomtom"].update(coverage=view.get("coverage",{}),segments=list(report.get("segments",{}).values()),
        incidents=report.get("incidents",{"status":"Unavailable","items":[]}),
        status=view["status"],routes=view["routes"],reasons=view["reasons"],
        usable=current["usable_flow"] if view["status"]!="UNAVAILABLE" else 0)
    return view
