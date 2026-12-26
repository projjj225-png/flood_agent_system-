"""Five bounded LLM roles, independent verification, and an advisory-only result."""
import copy
import json
import os
import threading
import time
from src.review_policy import RequestBudget, deadline
from pathlib import Path

from src.llm_evidence import ROLES, build_snapshot, canonical, packet_for, verify_response
from src.llm_provider import CompatibleClient, ProviderError, validate_endpoint

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config/llm_agents.json"
MISSING_KEY = "Set FLOOD_LLM_API_KEY in the project root .env or the backend environment, then restart start_project.ps1."
FAILURE_MESSAGES = {
    "API_KEY_MISSING": MISSING_KEY,
    "AUTH_FAILED": "Groq rejected authentication or access. Check the API key and model permissions, then restart the backend.",
    "RATE_LIMITED": "Groq rate limit reached. Wait for the provider cooldown before retrying.",
    "PROVIDER_TIMEOUT": "Groq timed out. Check the network connection and retry after the review interval.",
    "PROVIDER_UNAVAILABLE": "Could not reach Groq. Check the internet connection, proxy and firewall.",
    "PROVIDER_HTTP_ERROR": "Groq returned an HTTP error. Check the role details for the status and provider code.",
}


def empty_result(status, reason):
    return {"schema_version": "1.0", "status": status, "reason": reason,
            "reports": {}, "disagreements": [], "authorizes_actions": False,
            "affects_risk_assessment": False, "affects_disaster_state": False,
            "disclaimer": "LLM advisory review of a frozen evidence snapshot. Verified means exact claim/citation matching, not independent confirmation of source truth."}


def load_config(path=CONFIG_PATH):
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    cfg["enabled"] = os.environ.get("FLOOD_LLM_ENABLED", str(cfg.get("enabled", False))).lower() in ("1", "true")
    cfg["base_url"] = os.environ.get(cfg["base_url_env"], cfg.get("base_url", "")).strip()
    common = os.environ.get("FLOOD_LLM_MODEL", "").strip()
    review = os.environ.get("FLOOD_LLM_REVIEW_MODEL", common).strip()
    cfg["models"] = {role: os.environ.get("FLOOD_LLM_" + role.upper() + "_MODEL", "").strip()
                     or (review if role in ("reviewer", "coordinator") else common)
                     or cfg["models"].get(role, "") for role in ROLES}
    return validate_config(cfg)


def validate_config(cfg):
    cfg = copy.deepcopy(cfg)
    for key in ("enabled", "require_api_key", "require_multiple_models"):
        if type(cfg.get(key)) is not bool:
            raise ValueError("Invalid LLM setting: " + key)
    for key, low, high in (("timeout_seconds", 1, 30), ("max_output_tokens", 256, 4096),
                           ("max_response_bytes", 1024, 262144), ("minimum_interval_seconds", 1, 3600),
                           ("cache_seconds", 0, 3600)):
        v = cfg.get(key)
        if type(v) is not int or not low <= v <= high:
            raise ValueError("Invalid LLM bound: " + key)
    for key in ("requests_per_minute","requests_per_day"):
        if key in cfg and (type(cfg[key]) is not int or cfg[key]<5):
            raise ValueError("Budget must allow one complete review: "+key)
    if cfg.get("response_format") not in ("json_schema", "json_object") or cfg.get("token_parameter") not in ("max_tokens", "max_completion_tokens"):
        raise ValueError("Invalid provider compatibility settings")
    if cfg.get("reasoning_effort") not in (None, "low", "medium", "high"):
        raise ValueError("Invalid reasoning effort")
    if not isinstance(cfg.get("models"), dict) or set(cfg["models"]) != set(ROLES) or any(
            not isinstance(v, str) or len(v) > 150 for v in cfg["models"].values()):
        raise ValueError("Five role models are required")
    if not isinstance(cfg.get("api_key_env"), str) or not cfg["api_key_env"].isidentifier():
        raise ValueError("API key must be referenced by environment variable name")
    return cfg


class Orchestrator:
    def __init__(self, config, client=None, monotonic=time.monotonic):
        self.config = validate_config(config)
        self.monotonic = monotonic
        self._lock = threading.Lock()
        self._last_attempt = None
        self._cache = None
        self._retry_after = 0
        self.budget = RequestBudget(self.config,monotonic)
        self.roles = {}
        self.client = client

    def readiness(self):
        c = self.config
        if not c["enabled"]:
            return "DISABLED", ("LLM reviews are disabled. " + MISSING_KEY
                                if not os.environ.get(c["api_key_env"], "").strip()
                                else "LLM reviews are disabled. Start the API with --llm to enable reviews.")
        if not all(c["models"].values()):
            return "NOT_CONFIGURED", "Configure the analyst and reviewer/coordinator model IDs."
        if c["require_multiple_models"] and len(set(c["models"].values())) < 2:
            return "NOT_CONFIGURED", "The multi-model configuration requires at least two distinct model IDs."
        if self.client is None:
            try:
                validate_endpoint(c.get("base_url", ""))
            except ValueError:
                return "NOT_CONFIGURED", "Configure a valid OpenAI-compatible endpoint base URL."
            if c["require_api_key"] and not os.environ.get(c["api_key_env"], "").strip():
                return "NOT_CONFIGURED", MISSING_KEY
        return None

    def run(self, workflow, audit):
        readiness = self.readiness()
        if readiness:
            return empty_result(*readiness)
        if audit.write_errors:
            return empty_result("BLOCKED", "Upstream workflow audit is incomplete.")
        try:
            snapshot = build_snapshot(workflow)
        except (ValueError, TypeError, KeyError):
            return empty_result("BLOCKED", "No valid completed workflow snapshot.")
        if not self._lock.acquire(blocking=False):
            return empty_result("BUSY", "An LLM review is already running.")
        try:
            now = self.monotonic()
            if self._cache and self._cache[1] == (snapshot["snapshot_id"],bool(workflow.get("continuous_review"))) and now < self._cache[0]:
                cached = copy.deepcopy(self._cache[2])
                cached["cached"] = True
                if not audit.log(workflow["run_id"], "llm_review_cache_hit", snapshot_id=snapshot["snapshot_id"]):
                    audit.write_errors.append("LLM_AUDIT_WRITE_FAILED")
                    return empty_result("AUDIT_FAILED", "LLM review could not be audited.")
                return cached
            self._retry_after=max(self._retry_after,self.budget.until)
            if now < self._retry_after:
                blocked = empty_result("RATE_LIMITED", "Provider cooldown is active; no new review was requested.")
                blocked["retry_after_seconds"] = int(self._retry_after - now) + 1
                blocked["next_retry_at"]=deadline(blocked["retry_after_seconds"])
                return blocked
            if self._last_attempt is not None and now-self._last_attempt < self.config["minimum_interval_seconds"]:
                wait=int(self.config["minimum_interval_seconds"]-(now-self._last_attempt))+1
                return dict(empty_result("RATE_LIMITED", "Waiting for the local minimum review interval."),
                            retry_after_seconds=wait,next_retry_at=deadline(wait))
            self._last_attempt = now
            result = empty_result("COMPLETED", "All roles completed grounded advisory reports.")
            result.update(snapshot_id=snapshot["snapshot_id"], decision_id=workflow["decision_id"],
                          scope=snapshot["scope"], is_simulated=snapshot["scope"] == "simulated",
                          cached=False, configuration_version=self.config["version"],
                          models=copy.deepcopy(self.config["models"]),
                          distinct_models=len(set(self.config["models"].values())), max_calls=5,
                          authority={k: snapshot["facts"][k] for k in ("data.scope", "risk.level", "state.current", "workflow.authorization")})
            client = self.client or CompatibleClient(self.config)
            def run_role(role, upstream=None):
                packet = packet_for(snapshot, role, upstream)
                if workflow.get("continuous_review") and role in ROLES[:3]:
                    # The scope is also explicit on the packet. Keep decision-wide
                    # claims and recommendations for reviewer and coordinator.
                    packet["facts"]={k:v for k,v in packet["facts"].items() if k.startswith(role+".")}
                    code={"weather":"CHECK_WEATHER","river":"RECHECK_RIVER","traffic":"REVIEW_ROUTES"}[role]
                    packet["advisories"]={k:v for k,v in packet["advisories"].items() if k==code}
                # Reuse only exactly matching role facts, citations, advisories and dependencies.
                signature=canonical({k:v for k,v in packet.items() if k!="snapshot_id"})
                previous=self.roles.get(role)
                if previous and previous[0]==signature and self.monotonic()<previous[1]:
                    return dict(copy.deepcopy(previous[2]),cached=True,original_snapshot=previous[3])
                wait=self.budget.reserve()
                if wait:
                    return dict(role=role,model=self.config["models"][role],status="SKIPPED",
                        error_code="RATE_LIMITED",retry_after_seconds=wait,claims=[],advisories=[],
                        rejections=[],grounding_score=None)
                try:
                    response = client.generate(role, self.config["models"][role], copy.deepcopy(packet))
                    report = verify_response(response, packet)
                except ProviderError as exc:
                    report = {"role": role, "status": "FAILED", "error_code": str(exc), "claims": [], "advisories": [], "rejections": [], "grounding_score": None}
                    report.update(exc.details)
                    if str(exc)=="RATE_LIMITED":
                        report["retry_after_seconds"]=self.budget.throttle(report.get("retry_after_seconds",0))
                except Exception:
                    report = {"role": role, "status": "FAILED", "error_code": "AGENT_FAILED", "claims": [], "advisories": [], "rejections": [], "grounding_score": None}
                report["model"] = self.config["models"][role]
                if report["status"]=="VERIFIED":
                    self.roles[role]=(signature,self.monotonic()+self.config["cache_seconds"],copy.deepcopy(report),snapshot["snapshot_id"])
                return report
            # Never dispatch the next analyst before checking for a shared cooldown.
            reports = {role:run_role(role) for role in ROLES[:3]}
            # Rejected raw responses are never forwarded to another model.
            reports["reviewer"] = run_role("reviewer", copy.deepcopy(reports))
            if reports["reviewer"]["status"] == "VERIFIED":
                reports["coordinator"] = run_role("coordinator", copy.deepcopy(reports))
            else:
                reports["coordinator"] = {"role": "coordinator", "model": self.config["models"]["coordinator"],
                    "status": "SKIPPED", "error_code": "REVIEWER_NOT_VERIFIED", "claims": [], "advisories": [], "rejections": [], "grounding_score": None}
            result["reports"] = reports
            delays = [r.get("retry_after_seconds", self.config["minimum_interval_seconds"])
                      for r in reports.values() if r.get("error_code") == "RATE_LIMITED"]
            if delays:
                self._retry_after = self.monotonic() + max(delays)
                result["next_retry_at"]=deadline(max(delays))
            elif all(r["status"]=="VERIFIED" for r in reports.values()):
                self.budget.failures=0
                self.budget.save()
            result["disagreements"] = [{"role": role, **item} for role, report in reports.items() for item in report["rejections"]]
            if any(r["status"] != "VERIFIED" for r in reports.values()):
                result.update(status="PARTIAL", reason="Some roles abstained, failed, or returned unsupported claims; review the per-role status.")
                codes = {r.get("error_code") for r in reports.values()}
                for code, message in FAILURE_MESSAGES.items():
                    if code in codes:
                        result["reason"] = message
                        break
                if delays:
                    result["retry_after_seconds"] = max(delays)
            for role, report in reports.items():
                if not audit.log(workflow["run_id"], "llm_agent_report_verified", snapshot_id=snapshot["snapshot_id"], report=report):
                    audit.write_errors.append("LLM_AUDIT_WRITE_FAILED")
            if not audit.log(workflow["run_id"], "llm_review_completed", snapshot_id=snapshot["snapshot_id"], status=result["status"], distinct_models=result["distinct_models"], authorizes_actions=False):
                audit.write_errors.append("LLM_AUDIT_WRITE_FAILED")
            if audit.write_errors:
                return empty_result("AUDIT_FAILED", "LLM review could not be audited.")
            if not delays and not any(r["status"] == "FAILED" for r in reports.values()):
                remaining=min([self.config["cache_seconds"]]+[self.roles[r][1]-self.monotonic()
                              for r,v in reports.items() if v.get("cached")])
                result["expires_at"]=deadline(remaining)
                self._cache = (self.monotonic()+remaining, (snapshot["snapshot_id"],bool(workflow.get("continuous_review"))), copy.deepcopy(result))
            if delays and not any(r.get("http_status")==429 for r in reports.values()) and all(
                    r["status"]!="FAILED" for r in reports.values()):
                result["reason"]="Local request budget reached. Review paused."
            return result
        finally:
            self._lock.release()


_default_lock = threading.Lock()
_default = None


def get_orchestrator():
    global _default
    cfg = load_config()
    key = canonical(cfg)
    with _default_lock:
        if _default is None or _default[0] != key:
            runner=Orchestrator(cfg)
            if cfg["enabled"]:
                runner.budget.restore(CONFIG_PATH.parents[1]/"outputs/hybrid/groq-budget.json")
            _default = (key, runner)
        return _default[1]


def review_workflow(result, audit, orchestrator=None):
    try:
        return (orchestrator or get_orchestrator()).run(copy.deepcopy(result), audit)
    except Exception:
        return empty_result("UNAVAILABLE", "LLM review failed; deterministic workflow results remain authoritative.")
