"""Bounded fact packets and deterministic verification of LLM reports.

Models select/prioritize factual claims and advisory codes. Display text is
rendered from verified facts; unrestricted generated prose is never certified.
"""
import hashlib
import json
import math
import re

ROLES = ("weather", "river", "traffic", "reviewer", "coordinator")
REQUIRED = {"weather": ("weather.status",), "river": ("river.freshness",),
            "traffic": ("traffic.status",), "reviewer": ("risk.level", "data.scope"),
            "coordinator": ("risk.level", "data.scope", "workflow.authorization")}
ID = re.compile(r"[A-Za-z0-9_.:-]{1,150}\Z")


def obj(value):
    return value if isinstance(value, dict) else {}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else "UNKNOWN"


def numeric(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def build_snapshot(result):
    """Copy only bounded numeric/enumerated facts; never prompts, paths or credentials."""
    decision = result.get("decision_id")
    if not isinstance(decision, str) or not re.fullmatch(r"[a-f0-9]{64}", decision):
        raise ValueError("WORKFLOW_ID_REQUIRED")
    workflow_id = "workflow:" + decision
    records = obj(result.get("evidence_layer")).get("records") or []
    by_kind = {r.get("kind"): r for r in records if isinstance(r, dict)}
    facts = {}
    def add(key, label, value, kind=None):
        eid = obj(by_kind.get(kind)).get("evidence_id") if kind else workflow_id
        eid = eid if isinstance(eid, str) and ID.fullmatch(eid) else workflow_id
        facts[key] = {"fact_id": key, "label": label, "value": canonical(value), "evidence_ids": [eid]}
    scope = enum(obj(result.get("risk_assessment")).get("assessment_mode"), ("real", "simulated", "historical"))
    if scope == "UNKNOWN":
        raise ValueError("WORKFLOW_SCOPE_REQUIRED")
    add("data.scope", "Evidence scope", scope)
    add("risk.level", "Rule-based flood risk", enum(obj(result.get("risk_assessment")).get("risk_level"),
        ("LOW", "MODERATE", "HIGH", "CRITICAL", "INDETERMINATE")))
    add("state.current", "State used for permission decisions", enum(result.get("disaster_state"),
        ("NORMAL", "ALERT", "EMERGENCY", "RECOVERY")))
    add("state.proposed", "Evaluated next state (persistence is separate)", enum(
        obj(result.get("state_evaluation")).get("resulting_state"), ("NORMAL", "ALERT", "EMERGENCY", "RECOVERY")))
    add("workflow.authorization", "Real-world authorization", enum(result.get("real_world_authorization"),
        ("RESTRICTED", "HUMAN_AUTHORIZATION_REQUIRED")))
    trust = obj(result.get("trust"))
    add("trust.score", "Evidence reliability score (not hazard or authority)", numeric(trust.get("score")))
    river = obj(by_kind.get("RIVER_LEVEL"))
    add("river.level_m", "Reported river level in metres; consult freshness", numeric(obj(river.get("value")).get("river_level_m")), "RIVER_LEVEL")
    add("river.freshness", "River evidence freshness", enum(result.get("evidence_freshness"), ("FRESH", "STALE", "UNAVAILABLE")), "RIVER_LEVEL")
    add("river.quality", "River evidence quality", enum(result.get("evidence_quality"), ("ACCEPTABLE", "SUSPECT", "UNAVAILABLE")), "RIVER_LEVEL")
    add("river.trend", "River trend", enum(obj(river.get("value")).get("trend_direction"), ("RISING", "FALLING", "STABLE", "STEADY")), "RIVER_LEVEL")
    forecast=obj(result.get("advisory_forecast"))
    for row in forecast.get("rows",[]):
        h=row.get("hours")
        if h in (1,3,6,12,24):
            add(f"river.forecast_{h}h",f"Advisory +{h}h level (m), relative to forecast origin",numeric(row.get("level")))
    if forecast:
        add("river.forecast_origin","Forecast origin",forecast["origin"])
    count = result.get("conflicts_remaining")
    add("river.conflicts", "Unresolved river conflicts", count if type(count) is int and count >= 0 else None, "RIVER_LEVEL")
    weather = obj(by_kind.get("WEATHER_MODEL"))
    add("weather.status", "Weather model data status", enum(obj(weather.get("quality")).get("status"), ("OK", "PARTIAL", "DATA_UNAVAILABLE")), "WEATHER_MODEL")
    add("weather.freshness", "Weather evidence freshness", enum(obj(weather.get("freshness")).get("status"), ("FRESH", "STALE", "UNAVAILABLE")), "WEATHER_MODEL")
    rain = obj(obj(obj(weather.get("value")).get("rainfall_mm")).get("24h"))
    add("weather.rainfall_24h_mm", "Past 24-hour model rainfall estimate in mm (not gauge measurement)",
        numeric(rain.get("total_mm")) if rain.get("status") == "AVAILABLE" else None, "WEATHER_MODEL")
    traffic = obj(result.get("traffic_assessment"))
    add("traffic.status", "Traffic evidence status", enum(traffic.get("status"), ("ROUTES_USABLE", "ROUTE_BLOCKED", "ROUTES_UNCERTAIN", "UNAVAILABLE")), "TRAFFIC_ROUTES")
    for rid, value in list(obj(traffic.get("routes")).items())[:16]:
        if isinstance(rid, str) and re.fullmatch(r"[A-Z0-9_]{1,64}", rid):
            add("traffic.route." + rid, "Traffic condition for " + rid, enum(value,
                ("FREE_FLOW", "MODERATE", "HEAVY", "SEVERE", "BLOCKED", "UNKNOWN")), "TRAFFIC_ROUTES")
    advisories = {}
    def advisory(code, message, keys):
        advisories[code] = {"code": code, "message": message,
            "evidence_ids": sorted({eid for key in keys for eid in facts[key]["evidence_ids"]})}
    advisory("CONTINUE_MONITORING", "Continue monitoring; this report authorizes no action.", ["data.scope"])
    if result.get("evidence_freshness") != "FRESH" or result.get("conflicts_remaining") != 0:
        advisory("RECHECK_RIVER", "Ask an operator to recheck the river evidence and unresolved conflicts.", ["river.freshness", "river.conflicts"])
    if obj(weather.get("quality")).get("status") != "OK" or obj(weather.get("freshness")).get("status") != "FRESH":
        advisory("CHECK_WEATHER", "Review missing or outdated weather evidence.", ["weather.status", "weather.freshness"])
    if traffic.get("status") != "ROUTES_USABLE":
        advisory("REVIEW_ROUTES", "Ask an operator to verify route conditions; do not infer a safe evacuation route.", ["traffic.status"])
    advisory("REQUEST_OPERATOR_REVIEW", "Submit this evidence for human review; no approval or dispatch is issued.", ["risk.level", "workflow.authorization"])
    snapshot = {"scope": scope, "decision_id": decision, "facts": facts, "advisories": advisories}
    snapshot["snapshot_id"] = digest(snapshot)
    return snapshot


def packet_for(snapshot, role, upstream=None):
    prefixes = {"weather": ("weather.", "data.", "trust."),
                "river": ("river.", "risk.", "state.", "data.", "trust."),
                "traffic": ("traffic.", "risk.", "data.")}
    facts = {k: v for k, v in snapshot["facts"].items() if role not in prefixes or k.startswith(prefixes[role])}
    if role == "coordinator":
        reviewed = {c["fact_id"] for c in obj((upstream or {}).get("reviewer")).get("claims", [])}
        facts = {k: v for k, v in facts.items() if k in reviewed or k in REQUIRED[role]}
    return {"role": role, "snapshot_id": snapshot["snapshot_id"], "scope": snapshot["scope"],
            "required_fact_ids": list(REQUIRED[role]), "facts": facts,
            "advisories": snapshot["advisories"], "verified_upstream_reports": upstream or {}}


def response_schema(packet):
    citations = sorted({eid for f in packet["facts"].values() for eid in f["evidence_ids"]}
                       | {eid for a in packet["advisories"].values() for eid in a["evidence_ids"]})
    refs = {"type": "array", "items": {"type": "string", "enum": citations}, "minItems": 1, "maxItems": 4}
    def structure(properties):
        return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return structure({"role": {"type": "string", "enum": [packet["role"]]},
        "snapshot_id": {"type": "string", "enum": [packet["snapshot_id"]]}, "abstain": {"type": "boolean"},
        "claims": {"type": "array", "minItems": 0, "maxItems": 12, "items": structure({
            "fact_id": {"type": "string", "enum": list(packet["facts"])},
            "value": {"type": "string", "enum": sorted({f["value"] for f in packet["facts"].values()})}, "evidence_ids": refs})},
        "advisories": {"type": "array", "minItems": 0, "maxItems": 4 if packet["advisories"] else 0, "items": structure({
            "code": {"type": "string", **({"enum": list(packet["advisories"])} if packet["advisories"] else {})}, "evidence_ids": refs})}})


def verify_response(response, packet):
    result = {"role": packet["role"], "status": "REJECTED", "claims": [], "advisories": [],
              "rejections": [], "grounding_score": None, "authorizes_actions": False}
    def reject(code, fact_id=None):
        result["rejections"].append({"code": code, "fact_id": fact_id})
    if not isinstance(response, dict) or set(response) != {"role", "snapshot_id", "abstain", "claims", "advisories"}:
        reject("INVALID_REPORT_SCHEMA"); return result
    if response["role"] != packet["role"] or response["snapshot_id"] != packet["snapshot_id"]:
        reject("ROLE_OR_SNAPSHOT_MISMATCH"); return result
    claims, advisories = response["claims"], response["advisories"]
    if type(response["abstain"]) is not bool or not isinstance(claims, list) or not isinstance(advisories, list) or len(claims) > 12 or len(advisories) > 4:
        reject("INVALID_REPORT_SCHEMA"); return result
    if response["abstain"]:
        if claims or advisories:
            reject("ABSTENTION_CONTAINS_CLAIMS")
        else:
            result["status"] = "ABSTAINED"
        return result
    def refs_match(actual, expected):
        return isinstance(actual, list) and 1 <= len(actual) <= 4 and all(isinstance(v, str) for v in actual) and len(actual) == len(set(actual)) and set(actual) == set(expected)
    seen = set()
    for claim in claims:
        if not isinstance(claim, dict) or set(claim) != {"fact_id", "value", "evidence_ids"}:
            reject("INVALID_CLAIM_SCHEMA"); continue
        fid = claim["fact_id"]
        if not isinstance(fid, str) or fid not in packet["facts"]:
            reject("UNKNOWN_OR_OUT_OF_ROLE_FACT"); continue
        if fid in seen:
            reject("DUPLICATE_CLAIM", fid); continue
        seen.add(fid)
        fact = packet["facts"][fid]
        if claim["value"] != fact["value"]:
            reject("VALUE_MISMATCH", fid); continue
        if not refs_match(claim["evidence_ids"], fact["evidence_ids"]):
            reject("CITATION_MISMATCH", fid); continue
        result["claims"].append({**fact, "statement": fact["label"] + ": " + ("Unknown" if fact["value"] == "null" else str(json.loads(fact["value"]))), "status": "SUPPORTED"})
    for fid in packet["required_fact_ids"]:
        if fid not in {c["fact_id"] for c in result["claims"]}:
            reject("REQUIRED_FACT_MISSING", fid)
    chosen = set()
    for advisory in advisories:
        if not isinstance(advisory, dict) or set(advisory) != {"code", "evidence_ids"} or not isinstance(advisory["code"], str):
            reject("INVALID_ADVISORY_SCHEMA"); continue
        code = advisory["code"]
        expected = packet["advisories"].get(code)
        if expected is None or code in chosen or not refs_match(advisory["evidence_ids"], expected["evidence_ids"]):
            reject("UNSUPPORTED_ADVISORY"); continue
        chosen.add(code)
        result["advisories"].append(expected)
    passed = len(result["claims"]) + len(result["advisories"])
    result["grounding_score"] = round(100 * passed / (passed + len(result["rejections"])), 1) if passed or result["rejections"] else 0
    result["status"] = "VERIFIED" if not result["rejections"] else "PARTIAL" if passed else "REJECTED"
    return result
