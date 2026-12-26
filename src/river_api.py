"""Local HTTP API for river evidence (standard library only).

    python -m src.river_api --port 8765

Loopback /exercise supports GET snapshots and POST controls. /exercise.csv exports the active session.
Other POST routes support isolated demos and authenticated manual gauge batches.
    /health                         -> {"status": "ok", "schema_version": ...}
    /river/evidence?mode=auto       -> full evidence dict (see src.river_service)
    /river/evidence?mode=historical&as_of=2025-12-30T06:00:00%2B05:30
    /river/summary?mode=auto        -> decision_support block + identifiers

Binds to 127.0.0.1 by default. Live/auto results are cached for
``cache_seconds`` (default 300) so callers cannot hammer the provider; the
cache age is reported in the X-Evidence-Cache-Age header and the response.
"""

from __future__ import annotations
from src.river_sources import cache_still_valid

import argparse
import os
import secrets
import json
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from src.river_monitoring_agent import parse_timestamp
from src.river_service import (
    DEFAULT_CONFIG_PATH,
    MODE_AUTO,
    MODE_LIVE,
    MODES,
    SCHEMA_VERSION,
    RiverEvidenceService,
)


class EvidenceProvider:
    """Wraps the service with a small, thread-safe cache for live/auto calls."""

    def __init__(self, service: RiverEvidenceService, cache_seconds: float = 300.0,
                 monotonic=time.monotonic):
        self.service = service
        self.cache_seconds = cache_seconds
        self.monotonic = monotonic
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def get(self, mode: str, as_of: datetime | None) -> tuple[dict[str, Any], float | None]:
        cacheable = mode in (MODE_AUTO, MODE_LIVE) and self.cache_seconds > 0
        with self._lock:
            if cacheable and mode in self._cache:
                stored_at, evidence = self._cache[mode]
                age = self.monotonic() - stored_at
                if age < self.cache_seconds and cache_still_valid(evidence,age):
                    return evidence, age
            evidence = self.service.get_evidence(mode=mode, as_of=as_of)
            if cacheable:
                self._cache[mode] = (self.monotonic(), evidence)
            return evidence, 0.0 if cacheable else None


DEFAULT_REQUEST_TIMEOUT = 10.0  # seconds
MAX_DISCARD_BYTES = 64 * 1024
MAX_JSON_BODY_BYTES = 8 * 1024


ENDPOINTS = [
    "GET /health",
    "GET /river/evidence?mode=auto|live|historical|simulated[&as_of=ISO]",
    "GET /river/summary?mode=...",
    "GET /monitor", "GET /exercise", "GET /hybrid", "GET /hybrid.csv",
    "GET /dashboard?mode=real",
    "GET /dashboard?mode=simulated&scenario=NAME&state=NORMAL|ALERT|EMERGENCY|RECOVERY",
    "GET /dashboard?mode=simulated_live&scenario=stable|slowly-rising|rapidly-rising|falling"
    "&state=NORMAL|ALERT|EMERGENCY|RECOVERY",
    "GET /dashboard/analysis   (historical CWC analysis + forecast validation)",
    "GET /dashboard/historical-forecast[?origin=ISO] (independent test-period LSTM inference)",
    "POST /dashboard/manual-gauge (authenticated local gauge batch)",
    "GET /dashboard/scenarios",
    "GET /dashboard/sequence?name=flood-cycle|short-rise",
    "GET /dashboard/simulated-demo/scenarios",
    "POST /dashboard/simulated-demo/run  (scenario, start_state)",
]


def health_document(dashboard: Any = None) -> dict[str, Any]:
    """Report API and monitoring availability as separate health dimensions."""
    body: dict[str, Any] = {"status": "ok", "api_status": "CONNECTED",
                            "schema_version": SCHEMA_VERSION}
    if dashboard is None:
        body["monitoring"] = {"scheduler_status": "NOT_CONFIGURED",
                              "reason": "Dashboard and monitoring were disabled at startup."}
        return body

    jobs = getattr(dashboard, "continuous", None)
    if jobs is None:
        reason = getattr(dashboard, "scheduler_start_error", None)
        body["monitoring"] = {
            "scheduler_status": "START_FAILED" if reason else "STARTING",
            "snapshot_status": "UNAVAILABLE", "reason": reason or "Monitoring scheduler has not started.",
            "gauge": {"status": "WAITING", "reason": reason or "Monitoring scheduler has not started.",
                      "last_attempt_at": None, "last_fetch_at": None,
                      "last_valid_observation_at": None, "next_retry_at": None},
        }
        return body

    with jobs.guard:
        gauge = dict(jobs.health.get("NWDP", {}))
        last = jobs.last_gauge if isinstance(jobs.last_gauge, dict) else {}
        observed = parse_timestamp(last.get("observed_at"))
        now = parse_timestamp(jobs.clock().isoformat())
        maximum_age = jobs.dashboard.service.config.get("max_age_hours", 3.0)
        if observed is not None and now is not None and isinstance(maximum_age, (int, float)):
            age_hours = (now - observed).total_seconds() / 3600
            current_status = str(gauge.get("status", ""))
            can_refresh_age_status = current_status == "OK" or current_status.startswith("Stale")
            if age_hours > maximum_age and can_refresh_age_status:
                gauge["status"] = "STALE"
                gauge["reason"] = (f"Last verified observation was {observed.isoformat()} "
                                    f"({age_hours:.2f} h old; freshness limit {maximum_age:.2f} h).")
            elif age_hours < -5 / 60 and can_refresh_age_status:
                gauge["status"] = "INVALID TIMESTAMP"
                gauge["reason"] = "Last verified observation is more than five minutes in the future."
        monitor_doc = jobs.monitor.doc if isinstance(jobs.monitor.doc, dict) else {}
        monitor_error = monitor_doc.get("error")
        scheduler = "RUNNING" if jobs.started and not jobs.stopped.is_set() else "STOPPED"
        body["monitoring"] = {
            "scheduler_status": scheduler,
            "snapshot_status": "UNAVAILABLE" if monitor_error else "AVAILABLE",
            "reason": monitor_error,
            "gauge": {
                "status": gauge.get("status", "WAITING FOR FIRST CHECK"),
                "reason": gauge.get("reason"),
                "last_attempt_at": gauge.get("attempt"),
                "last_fetch_at": gauge.get("success"),
                "last_valid_observation_at": observed.isoformat() if observed else None,
                "next_retry_at": gauge.get("next"),
            },
        }
    return body


def start_monitoring(dashboard: Any, service: RiverEvidenceService) -> None:
    """Start monitoring independent of the API bind address (including containers)."""
    if dashboard is None:
        return
    from src.continuous import Continuous
    dashboard.live_archive = service.resolve_path("outputs/live/dashboard.jsonl")
    try:
        Continuous(dashboard).start()
    except Exception as exc:
        dashboard.scheduler_start_error = f"Monitoring scheduler failed to start ({type(exc).__name__})."
        print(dashboard.scheduler_start_error, file=sys.stderr)


def make_handler(provider: EvidenceProvider,
                 request_timeout: float | None = DEFAULT_REQUEST_TIMEOUT,
                 dashboard: Any = None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RiverEvidenceAPI/" + SCHEMA_VERSION

        def _send(self, code: int, body: dict[str, Any], cache_age: float | None = None):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if cache_age is not None:
                self.send_header("X-Evidence-Cache-Age", f"{cache_age:.1f}")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt: str, *args: Any) -> None:  # quieter test output
            sys.stderr.write("river_api: " + (fmt % args) + "\n")

        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            parts = urlsplit(self.path)
            query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
            if hasattr(dashboard,"exercise"):
                if parts.path in ("/research","/research.csv"):
                    from src.research_trials import export
                    report=dashboard.continuous.experiments.report
                    if parts.path=="/research": return self._send(200,report)
                    if not report.get("rows"): return self._send(409,{"error":"Run trials first"})
                    data=export(report).encode("utf-8-sig")
                    self.send_response(200)
                    self.send_header("Content-Type","text/csv; charset=utf-8")
                    self.send_header("Content-Disposition","attachment; filename=research.csv")
                    self.send_header("Content-Length",str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
                if parts.path == "/monitor":
                    return self._send(200,dashboard.continuous.monitor.doc)
                if parts.path in ("/exercise","/hybrid"):
                    return self._send(200,dashboard.continuous.snapshot(parts.path[1:]))
                if parts.path == "/hybrid.csv":
                    data = dashboard.hybrid.export()
                    self.send_response(200)
                    self.send_header("Content-Type","text/csv; charset=utf-8")
                    self.send_header("Content-Disposition","attachment; filename=hybrid-research.csv")
                    self.send_header("Content-Length",str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
                if parts.path == "/exercise.csv":
                    data = dashboard.exercise.export()
                    self.send_response(200)
                    self.send_header("Content-Type","text/csv; charset=utf-8")
                    self.send_header("Content-Disposition","attachment; filename=simulation-audit.csv")
                    self.send_header("Content-Length",str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
            if parts.path == "/health":
                return self._send(200, health_document(dashboard))
            if parts.path == "/":
                return self._send(200, {"service": "River evidence API",
                                        "schema_version": SCHEMA_VERSION,
                                        "endpoints": ENDPOINTS
                                        if dashboard is not None else ENDPOINTS[:3]})
            if parts.path.startswith("/dashboard") and dashboard is not None:
                return self._dashboard(parts.path, query)
            if parts.path not in ("/river/evidence", "/river/summary"):
                return self._send(404, {"error": "not found", "path": parts.path})
            mode = query.get("mode", MODE_AUTO)
            if mode not in MODES:
                return self._send(400, {"error": f"mode must be one of {', '.join(MODES)}"})
            as_of = None
            if "as_of" in query:
                as_of = parse_timestamp(query["as_of"])
                if as_of is None:
                    return self._send(400, {"error": "as_of must be a timezone-aware ISO 8601 "
                                                     "time (encode '+' as %2B)"})
            try:
                evidence, age = provider.get(mode, as_of)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception as exc:  # never crash the server; never invent data
                return self._send(500, {"error": f"internal error: {type(exc).__name__}",
                                        "status": "DATA_UNAVAILABLE"})
            if age is not None:
                evidence = {**evidence, "cache_age_seconds": round(age, 1)}
            if parts.path == "/river/summary":
                body = {k: evidence[k] for k in ("schema_version", "evidence_id", "status",
                                                 "source_label", "station_id", "observed_at",
                                                 "generated_at")}
                body["decision_support"] = evidence["decision_support"]
                return self._send(200, body, age)
            return self._send(200, evidence, age)

        def _dashboard(self, path: str, query: dict[str, str]) -> None:
            """Read-only dashboard routes. Only whitelisted query keys are accepted."""
            allowed = {"/dashboard": {"mode", "scenario", "state"},
                       "/dashboard/scenarios": set(), "/dashboard/sequence": {"name"},
                       "/dashboard/analysis": set(),
                       "/dashboard/weather-level": set(),
                       "/dashboard/historical-forecast": {"origin"},
                       "/dashboard/simulated-demo/scenarios": set()}
            if path not in allowed:
                return self._send(404, {"error": "not found", "path": path})
            unknown = sorted(set(query) - allowed[path])
            if unknown:
                return self._send(400, {"error": f"unknown query parameter(s): "
                                                 f"{', '.join(unknown)}"})
            try:
                if hasattr(dashboard,"continuous"):
                    if path=="/dashboard" and query.get("mode","real")=="real" and not (query.get("scenario") or query.get("state")):
                        return self._send(200,dashboard.continuous.snapshot("real"))
                    if path=="/dashboard/weather-level":
                        return self._send(200,dashboard.continuous.estimate or {"status":"UNAVAILABLE"})
                if path == "/dashboard/scenarios":
                    return self._send(200, dashboard.scenarios())
                if path == "/dashboard/simulated-demo/scenarios":
                    return self._send(200, dashboard.simulated_demo_scenarios())
                if path == "/dashboard/weather-level":
                    from src.weather_level_service import weather_report
                    return self._send(200, weather_report())
                if path == "/dashboard/analysis":
                    doc = dashboard.analysis()
                    return self._send(500 if doc.get("error") else 200, doc)
                if path == "/dashboard/historical-forecast":
                    return self._send(200, dashboard.historical_forecast(query.get("origin")))
                if path == "/dashboard/sequence":
                    doc, age = dashboard.sequence(query.get("name", "flood-cycle"))
                else:
                    doc, age = dashboard.get(query.get("mode", "real"), query.get("scenario"),
                                             query.get("state"))
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception as exc:  # never crash the server; never invent data
                return self._send(500, {"error": f"internal error: {type(exc).__name__}",
                                        "status": "DATA_UNAVAILABLE"})
            body = {**doc, "cache_age_seconds": round(age, 1)}
            return self._send(500 if doc.get("error") else 200, body, age)

        def _discard_body(self) -> None:
            """Read (and drop) the declared request body before replying.

            Closing a socket whose receive buffer still holds unread bytes makes the
            OS send a TCP RST instead of a normal close; the client then loses the
            response (ConnectionAbortedError/ConnectionResetError). Bodies over
            MAX_DISCARD_BYTES or an invalid length are not read and the connection
            is closed, as before.
            """
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                length = -1
            if 0 < length <= MAX_DISCARD_BYTES:
                try:
                    self.rfile.read(length)
                except OSError:  # includes the socket timeout for a stalled client
                    pass
            self.close_connection = True

        def do_POST(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            manual = parts.path == "/dashboard/manual-gauge"
            if manual:
                token = os.environ.get("GAUGE_TOKEN","")
                auth = self.headers.get("Authorization","")
                if (self.client_address[0] not in ("127.0.0.1","::1") or len(token)<32
                        or not secrets.compare_digest(auth.encode(),("Bearer "+token).encode())):
                    self._discard_body()
                    return self._send(403, {"error":"Local gauge authentication required"})
            exercise = parts.path in ("/exercise","/hybrid","/review","/research") and hasattr(dashboard,"exercise") and self.client_address[0] in ("127.0.0.1","::1")
            if (not manual and not exercise and parts.path != "/dashboard/simulated-demo/run") or dashboard is None:
                self._discard_body()
                return self._send(405, {"error": "read-only API"})

            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._discard_body()
                return self._send(400, {"error": "Content-Length must be a valid integer."})
            if length < 1:
                return self._send(400, {"error": "A JSON request body is required."})
            if length > MAX_JSON_BODY_BYTES:
                self._discard_body()
                return self._send(413, {"error": "JSON request body is too large."})
            if self.headers.get_content_type() != "application/json":
                self._discard_body()
                return self._send(415, {"error": "Content-Type must be application/json."})

            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    return self._send(400, {"error": "Request body was incomplete."})
                body = json.loads(raw.decode("utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                return self._send(400, {"error": "Request body must be valid UTF-8 JSON."})
            if parts.query:
                return self._send(400, {"error": "Query parameters are not accepted."})
            if exercise:
                try:
                    if not isinstance(body,dict): raise ValueError("JSON object required")
                    if parts.path=="/research":
                        dashboard.continuous.experiments.start(dashboard._analysis_eval)
                        return self._send(202,{"status":"Running"})
                    if parts.path=="/review":
                        from src.research_control import review
                        jobs=dashboard.continuous
                        if not isinstance(body.get("id"),str): raise ValueError("Request ID required")
                        if body.get("developer") is True:
                            session=dashboard.exercise
                            with session.lock:
                                item=review(session.db,session.x["id"],body["id"],body.get("status"))
                                for r in session.doc["control"]["reviews"]:
                                    if r["id"]==item["id"]: r.update(item)
                                session.save()
                        else:
                            with jobs.guard:
                                scope=jobs.monitor.doc.get("operating_mode")
                                if not scope: raise ValueError("Monitoring unavailable")
                                item=review(jobs.db,scope,body["id"],body.get("status"))
                                jobs.monitor.version=None
                        return self._send(200,item)
                    if parts.path=="/hybrid" and (not isinstance(body,dict) or body.get("action") not in ("Approve","Reject")):
                        return self._send(400,{"error":"Use developer testing for scenario inputs."})
                    if parts.path=="/hybrid" and dashboard.continuous.monitor.doc.get("permissions",{}).get("Emergency action approval")!="ESCALATE":
                        return self._send(409,{"error":"Emergency approval gates not satisfied"})
                    if parts.path=="/hybrid" and (not dashboard.continuous.monitor.doc.get("eligible")
                            or not dashboard.continuous.monitor.doc.get("hybrid") or not dashboard.continuous.weather_input()):
                        return self._send(409,{"error":"Research evidence no longer eligible."})
                    session = dashboard.hybrid if parts.path=="/hybrid" else dashboard.exercise
                    return self._send(200,session.control(body))
                except ValueError as exc:
                    return self._send(400,{"error":str(exc)})
            if manual:
                from src.manual_gauge import evaluate_batch
                try:
                    return self._send(200,evaluate_batch(dashboard,body))
                except ValueError as exc:
                    return self._send(400,{"error":str(exc)})
            if not isinstance(body, dict) or set(body) != {"scenario", "start_state"} \
                    or not isinstance(body.get("scenario"), str) \
                    or not isinstance(body.get("start_state"), str):
                return self._send(400, {"error": "Body must contain scenario and start_state."})
            try:
                doc = dashboard.run_simulated_demo(body["scenario"], body["start_state"])
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception as exc:
                return self._send(500, {"error": f"internal error: {type(exc).__name__}",
                                        "status": "DATA_UNAVAILABLE"})
            return self._send(500 if doc.get("error") else 200, doc)

    Handler.timeout = request_timeout  # socket timeout: a stalled client cannot pin a thread
    return Handler


def create_server(service: RiverEvidenceService, host: str = "127.0.0.1", port: int = 8765,
                  cache_seconds: float = 300.0,
                  request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
                  dashboard: Any = None) -> ThreadingHTTPServer:
    """``dashboard``: a DashboardService for the /dashboard routes (None: not served)."""
    return ThreadingHTTPServer((host, port),
                               make_handler(EvidenceProvider(service, cache_seconds),
                                            request_timeout, dashboard))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve river evidence over local HTTP.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--cache-seconds", type=float, default=300.0)
    parser.add_argument("--state-file", default="outputs/state/real_state.json",
                        help="Real-scope state record shown by /dashboard (read only; never "
                             "written by the API).")
    parser.add_argument("--llm", action="store_true", help="Enable configured LLM advisory reviews (up to five provider calls per evaluation).")
    parser.add_argument("--no-dashboard", action="store_true",
                        help="Serve only the original /health and /river routes.")
    args = parser.parse_args(argv)
    from src.llm_env import load_llm_key
    load_llm_key()
    if args.llm:
        os.environ["FLOOD_LLM_ENABLED"] = "1"
    try:
        service = RiverEvidenceService.from_file(args.config)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    dashboard = None
    if not args.no_dashboard:
        from src.dashboard_service import DashboardService
        dashboard = DashboardService(service, state_file=args.state_file,
                                     cache_seconds=args.cache_seconds)
    server = create_server(service, args.host, args.port, args.cache_seconds,
                           dashboard=dashboard)
    start_monitoring(dashboard, service)
    print(f"River evidence API on http://{args.host}:{server.server_address[1]} "
          "(Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
