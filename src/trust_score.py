"""Explainable evidence reliability, independent of hazard and authorization.

Consumes validated workflow records. Missing agents earn zero, without weight
redistribution. Scores describe evidence at the evaluation clock, including
explicitly labelled simulation/replay clocks; they are not probabilities.
"""
from __future__ import annotations

import copy
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from src.river_monitoring_agent import parse_timestamp

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config/trust_scoring.json"
KINDS = {"river": "RIVER_LEVEL", "weather": "WEATHER_MODEL", "traffic": "TRAFFIC_ROUTES"}
FACTORS = {"provenance", "freshness", "quality", "completeness", "consistency", "timestamps"}
CAPS = {"missing_river", "unusable_river", "missing_agent", "unusable_agent", "historical", "audit_incomplete"}
DISCLAIMER = "Evidence reliability only; not flood risk, a probability, or permission to act. Prototype rubric."


def obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_config(path: str | Path = CONFIG_PATH) -> dict:
    return validate_config(json.loads(Path(path).read_text(encoding="utf-8")))


def validate_config(config: Any) -> dict:
    if not isinstance(config, dict) or not isinstance(config.get("version"), str):
        raise ValueError("Trust scoring configuration needs a version.")
    for key, names in (("agent_weights", set(KINDS)), ("factor_weights", FACTORS)):
        weights = config.get(key)
        if not isinstance(weights, dict) or set(weights) != names or any(
                not number(v) or v <= 0 for v in weights.values()) or not math.isclose(sum(weights.values()), 1):
            raise ValueError(f"{key} must define positive weights summing to 1.")
    bands = obj(config.get("bands"))
    if set(bands) != {"HIGH", "MODERATE", "LOW"} or any(not number(v) for v in bands.values()) \
            or not 0 < bands["LOW"] < bands["MODERATE"] < bands["HIGH"] <= 100:
        raise ValueError("Trust bands must be ordered within 0-100.")
    caps = obj(config.get("caps"))
    if set(caps) != CAPS or any(not number(v) or not 0 <= v <= 100 for v in caps.values()):
        raise ValueError("Trust caps must be finite numbers within 0-100.")
    if not number(config.get("future_skew_minutes")) or not 0 <= config["future_skew_minutes"] <= 5:
        raise ValueError("Clock skew must be between 0 and 5 minutes.")
    for key,limit in (("recovery_ceiling",100),("recovery_step",100),("conflict_penalty",100),("unchecked_fraction",1),("simulated_provenance",100),("simulated_agreement",100)):
        if not number(config.get(key)) or not 0 <= config[key] <= limit:
            raise ValueError("Invalid verification weight")
    return copy.deepcopy(config)


def unavailable(reason: str) -> dict:
    return {"schema_version": "1.0", "status": "UNAVAILABLE", "score": None,
            "band": "UNAVAILABLE", "agents": {}, "factors": {}, "caps_applied": [],
            "reasons": [reason], "authorizes_actions": False, "affects_risk_assessment": False,
            "affects_disaster_state": False, "disclaimer": DISCLAIMER}


def _agent(name: str, record: dict, result: dict, scope: str, now: datetime, cfg: dict) -> dict:
    klass = record.get("evidence_class")
    present = bool(record) and klass != "UNAVAILABLE"
    view = {"score": 0.0, "present": present, "evidence_id": record.get("evidence_id"),
            "evidence_class": klass, "is_simulated": klass == "SIMULATED", "reasons": [], "factors": {}}
    values = {key: 0.0 for key in FACTORS}
    explanations = {key: "No usable source record." for key in FACTORS}
    def factor(key, value, why):
        values[key], explanations[key] = float(value), why
    if not present:
        view["reasons"].append("EVIDENCE_MISSING")
    else:
        validation = obj(record.get("validation"))
        findings = validation.get("findings") or []
        codes = {f.get("code") for f in findings if isinstance(f, dict)}
        source = obj(record.get("source"))
        verification = obj(record.get("verification"))
        traceable = bool(record.get("evidence_id") and source.get("name"))
        source_points = {"LIVE_VERIFIED": 100, "SIMULATED": cfg["simulated_provenance"], "MODEL_ESTIMATE": 80,
                         "MODEL_STALE": 80, "HISTORICAL_NOT_CURRENT": 80, "LIVE_STALE": 80,
                         "LIVE_UNVERIFIED": 40}.get(klass, 0)
        if klass != "SIMULATED" and name == "traffic" and verification.get("status") == "PROVIDER_REPORTED":
            source_points = 80
        explanation = f"Traceable source class {klass}. Provider reports are not independently verified."
        original_points=source_points
        history = obj(result.get("validation_history")).get(name)
        if history and all(type(v) is bool for v in history):
            rate = sum(history) / len(history)
            source_points *= .5 + .5 * rate
            explanation += f" Previous {len(history)} {scope} checks passed {rate:.0%} of the time."
        view["history_adjustment"]=round((source_points-original_points)*cfg["factor_weights"]["provenance"],4) if traceable else 0
        factor("provenance", source_points if traceable else 0, explanation)
        stamp = record.get("retrieved_at") if name == "traffic" else record.get("observed_at")
        observed = parse_timestamp(stamp) if isinstance(stamp, str) else None
        retrieved = parse_timestamp(record["retrieved_at"]) if isinstance(record.get("retrieved_at"), str) else None
        age = (now - observed).total_seconds() / 3600 if observed else None
        skew = cfg["future_skew_minutes"] / 60
        time_ok = age is not None and age >= -skew and not (
            retrieved and ((retrieved - now).total_seconds() > skew * 3600
                           or (observed - retrieved).total_seconds() > skew * 3600))
        factor("timestamps", 100 if time_ok else 0, "Valid aware time within clock-skew limits." if time_ok else "Missing, invalid or inconsistent timestamp.")
        maximum = obj(record.get("freshness")).get("max_age_hours")
        fresh = time_ok and number(maximum) and maximum > 0 and age <= maximum
        factor("freshness", max(0, 100 - 50 * max(0, age) / maximum) if fresh else 0,
               f"Age {round(age, 3) if age is not None else 'unknown'} h; limit {maximum} h. Traffic uses retrieval age.")
        quality = {"VALID": 100, "DEGRADED": 60, "INVALID": 0}.get(validation.get("status"), 0)
        value_ok = bool(record.get("value"))
        if name == "river":
            value_ok = number(obj(record.get("value")).get("river_level_m"))
        if name=="river" and result.get("sensor_offline"):
            value_ok=False
            view["reasons"].append("SENSOR_OFFLINE")
        if not value_ok:
            quality = 0
            view["reasons"].append("VALUE_MISSING_OR_INVALID")
        if name == "traffic":
            routes = obj(obj(result.get("traffic_assessment")).get("routes"))
            quality = 100 * sum(v in ("FREE_FLOW", "MODERATE", "HEAVY", "SEVERE", "BLOCKED")
                                for v in routes.values()) / len(routes) if routes else 0
        factor("quality", quality, "Validated data quality; a confidently reported road closure is valid evidence.")
        checks = [traceable, observed is not None, value_ok,
                  validation.get("status") in ("VALID", "DEGRADED")]
        factor("completeness", 100 * sum(checks) / len(checks), "Coverage of provenance, time, value and validation.")
        consistent = validation.get("status") in ("VALID", "DEGRADED") and not codes.intersection(
            {"MODE_MISMATCH", "TIME_MISMATCH", "SOURCE_MISMATCH", "LOCATION_MISMATCH"})
        if name == "river":
            conflicts = result.get("conflicts_remaining")
            consistent = consistent and type(conflicts) is int and conflicts == 0
        cross = obj(result.get("cross_source_check"))
        checked = name == "river" and cross.get("status") == "CONSISTENT" and (cross.get("overlapping_timestamps") or 0)>0
        if checked and scope=="real" and not any(obj(obj(r).get("value")).get("instrument")
                for r in obj(result.get("evidence_layer")).get("records",[])):
            checked=False
        if not value_ok:
            view["comparison"] = "MISSING"
            factor("consistency",0,"Missing measurement. No evidence to compare.")
        elif not consistent:
            view["comparison"] = "CONFLICT" if name=="river" and result.get("conflicts_remaining") else "INVALID"
            factor("consistency",0,"Unresolved contradiction or invalid evidence. No consistency credit.")
        elif not checked:
            view["comparison"] = "NOT_CHECKED"
            factor("consistency",100*cfg["unchecked_fraction"],
                   "Internal checks only. Missing independent comparison limits consistency credit.")
        elif scope=="simulated":
            view["comparison"] = "SIMULATED_AGREEMENT"
            factor("consistency",cfg["simulated_agreement"],"Generated sensors agree. This is not independent verification.")
        else:
            view["comparison"] = "CONSISTENT"
            factor("consistency",100,"Overlapping readings agree within tolerance. Source verification is separate.")
        scope_ok = scope in ("real", "historical", "simulated") and (klass == "SIMULATED") == (scope == "simulated")
        if not scope_ok or not time_ok:
            view["reasons"].append("SCOPE_MISMATCH" if not scope_ok else "INVALID_TIMESTAMPS")
            values = {key: 0.0 for key in FACTORS}
        view["fresh"] = bool(fresh)
        view["valid"] = validation.get("status") in ("VALID", "DEGRADED") and scope_ok and time_ok and value_ok
        view["reasons"] += sorted(str(code) for code in codes if code)
    view["factors"] = {key: {"score": values[key], "weight": weight,
                               "contribution": round(values[key] * weight, 4),
                               "explanation": explanations[key]} for key, weight in cfg["factor_weights"].items()}
    view["score"] = round(sum(values[k] * w for k, w in cfg["factor_weights"].items()), 2)
    view["penalty"]=cfg["conflict_penalty"] if view.get("comparison")=="CONFLICT" else 0
    view["score"]=max(0,round(view["score"]-view["penalty"],2))
    view["uncapped_score"] = view["score"]
    maximum=100-view["penalty"] if present else 0
    if present and view.get("valid") and view.get("fresh") and not view["penalty"] and history and False in history:
        passed=list(reversed(history)).index(False)
        maximum=min(maximum,cfg["recovery_ceiling"]+passed*cfg["recovery_step"])
        if view["score"]>maximum:
            view["score"]=maximum
            view["reasons"].append("RECOVERING_AFTER_VALIDATION_FAILURE")
    view["maximum"]=min(maximum,29) if not view.get("valid") else maximum
    if present and not view.get("valid"):
        view["score"] = min(view["score"], 29)
        view["reasons"].append("INVALID_EVIDENCE_SCORE_CAPPED")
    return view


def compute_trust_score(result: Any, *, now: datetime, config: dict | None = None) -> dict:
    """Pure scoring of a validated workflow result; malformed inputs yield no score."""
    try:
        cfg = load_config() if config is None else validate_config(config)
        if not isinstance(result, dict) or now.tzinfo is None:
            return unavailable("INVALID_TRUST_INPUT")
        scope = obj(result.get("risk_assessment")).get("assessment_mode", "unknown")
        if scope not in ("real", "historical", "simulated"):
            return unavailable("UNKNOWN_EVIDENCE_SCOPE")
        layer = obj(result.get("evidence_layer"))
        if layer.get("error") or not isinstance(layer.get("records"), list):
            return unavailable("EVIDENCE_LAYER_UNAVAILABLE")
        agents = {}
        for name, kind in KINDS.items():
            matches = [r for r in layer["records"] if isinstance(r, dict) and r.get("kind") == kind]
            if len(matches) > 1:
                return unavailable("DUPLICATE_PRIMARY_RECORD")
            agents[name] = _agent(name, matches[0] if matches else {}, result, scope, now, cfg)
            agents[name]["weight"] = cfg["agent_weights"][name]
            agents[name]["contribution"] = round(agents[name]["score"] * agents[name]["weight"], 4)
        return combine_scores(agents,layer,scope,now,cfg)
    except Exception:
        return unavailable("TRUST_SCORING_FAILED")


def combine_scores(agents,layer,scope,now,cfg):
    raw = sum(a["contribution"] for a in agents.values())
    river = agents["river"]
    conditions = {"missing_river": not river["present"],
                  "unusable_river": not river.get("fresh") or not river.get("valid")
                  or river["factors"]["consistency"]["score"] == 0
                  or (scope == "real" and river["evidence_class"] != "LIVE_VERIFIED"),
                  "missing_agent": any(not a["present"] for a in agents.values()),
                  "unusable_agent": any(a["present"] and (not a.get("fresh") or not a.get("valid")) for a in agents.values()),
                  "historical": scope == "historical", "audit_incomplete": layer.get("audit_complete") is not True}
    caps = [{"reason": k, "maximum": cfg["caps"][k]} for k, active in conditions.items() if active]
    score = round(min([raw] + [c["maximum"] for c in caps]), 2)
    band = next((key for key in ("HIGH", "MODERATE", "LOW") if score >= cfg["bands"][key]), "VERY_LOW")
    return {"schema_version": "1.0", "status": "SCORED", "config_version": cfg["version"],
            "evaluated_at": now.isoformat(), "scope": scope, "is_simulated": scope == "simulated",
            "data_label": {"simulated": "SIMULATED EVIDENCE", "historical": "HISTORICAL EVIDENCE", "real": "REAL-SOURCE EVIDENCE"}.get(scope, "UNKNOWN SCOPE"),
            "score": score, "uncapped_score": round(raw, 2), "band": band,
            "agents": agents, "caps_applied": caps, "reasons": [c["reason"] for c in caps],
            "factors": {k: round(sum(a["factors"][k]["score"] * a["weight"] for a in agents.values()), 2) for k in cfg["factor_weights"]},
            "configuration": cfg, "authorizes_actions": False, "affects_risk_assessment": False,
            "affects_disaster_state": False, "disclaimer": DISCLAIMER}
