"""End-to-end tests for the local HTTP API (real sockets on 127.0.0.1, offline data)."""

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from src.river_api import EvidenceProvider, create_server, health_document, start_monitoring
from tests.nwdp_fixtures import FakeSession
from tests.test_river_service import clean_live_session, make_service


@pytest.fixture
def api(tmp_path):
    session = clean_live_session()
    service = make_service(tmp_path, session)
    server = create_server(service, "127.0.0.1", 0, cache_seconds=300)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    yield base, session
    server.shutdown()
    server.server_close()


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status, dict(response.headers), json.loads(response.read())
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), json.loads(err.read())


def test_health(api):
    base, _ = api
    status, _, body = get(base + "/health")
    assert status == 200 and body["status"] == "ok"


def test_health_separates_api_scheduler_and_gauge_freshness():
    now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    ist = timezone(timedelta(hours=5, minutes=30))
    observed = (now - timedelta(hours=4)).astimezone(ist).isoformat()
    jobs = SimpleNamespace(
        guard=threading.RLock(), health={"NWDP": {"status": "OK", "attempt": now.isoformat(),
            "success": now.isoformat(), "next": (now + timedelta(minutes=20)).isoformat()}},
        last_gauge={"observed_at": observed}, monitor=SimpleNamespace(doc={}),
        started=True, stopped=threading.Event(), clock=lambda: now,
        dashboard=SimpleNamespace(service=SimpleNamespace(config={"max_age_hours": 3.0})),
    )
    dashboard = SimpleNamespace(continuous=jobs)
    body = health_document(dashboard)
    assert body["api_status"] == "CONNECTED"
    assert body["monitoring"]["scheduler_status"] == "RUNNING"
    assert body["monitoring"]["gauge"]["status"] == "STALE"
    assert body["monitoring"]["gauge"]["last_valid_observation_at"] == (now - timedelta(hours=4)).isoformat()
    assert "4.00 h old" in body["monitoring"]["gauge"]["reason"]
    assert body["monitoring"]["gauge"]["next_retry_at"] == (now + timedelta(minutes=20)).isoformat()

    jobs.last_gauge = {"observed_at": (now - timedelta(hours=2)).astimezone(ist).isoformat()}
    assert health_document(dashboard)["monitoring"]["gauge"]["status"] == "OK"

    jobs.last_gauge = {}
    jobs.health["NWDP"] = {"status": "UNAVAILABLE", "reason": "Provider request failed.",
                            "next": (now + timedelta(minutes=5)).isoformat()}
    missing = health_document(dashboard)["monitoring"]["gauge"]
    assert missing["status"] == "UNAVAILABLE"
    assert missing["reason"] == "Provider request failed."
    assert missing["last_valid_observation_at"] is None
    assert missing["next_retry_at"] == (now + timedelta(minutes=5)).isoformat()


def test_monitoring_startup_is_not_tied_to_loopback_bind(monkeypatch):
    from src import continuous
    started = []

    class FakeContinuous:
        def __init__(self, dashboard):
            self.dashboard = dashboard
        def start(self):
            started.append(self.dashboard)

    monkeypatch.setattr(continuous, "Continuous", FakeContinuous)
    service = SimpleNamespace(resolve_path=lambda path: path)
    dashboard = SimpleNamespace()
    start_monitoring(dashboard, service)
    assert started == [dashboard]
    assert dashboard.live_archive == "outputs/live/dashboard.jsonl"

    class FailingContinuous(FakeContinuous):
        def start(self):
            raise RuntimeError("lock unavailable")

    monkeypatch.setattr(continuous, "Continuous", FailingContinuous)
    failed = SimpleNamespace()
    start_monitoring(failed, service)
    assert health_document(failed)["monitoring"]["scheduler_status"] == "START_FAILED"


def test_evidence_live_and_cache(api):
    base, session = api
    status, headers, body = get(base + "/river/evidence?mode=live")
    assert status == 200
    assert body["source_label"] == "LIVE_VERIFIED"
    assert body["river_level_m"] == 74.95
    calls_after_first = len(session.calls)
    status, headers, again = get(base + "/river/evidence?mode=live")
    assert again["evidence_id"] == body["evidence_id"]
    assert len(session.calls) == calls_after_first  # served from cache
    assert "X-Evidence-Cache-Age" in headers


def test_summary_historical_replay(api):
    base, _ = api
    status, _, body = get(base + "/river/summary?mode=historical&as_of=2025-12-30T06:00:00%2B05:30")
    assert status == 200
    assert body["source_label"] == "HISTORICAL_CSV"
    assert body["decision_support"]["last_known_level_m"] == 74.9
    assert body["decision_support"]["current_evidence_usable"] is False


@pytest.mark.parametrize("path,code", [
    ("/river/evidence?mode=guess", 400),
    ("/river/evidence?mode=historical&as_of=yesterday", 400),
    ("/river/evidence?mode=live&as_of=2025-12-30T06:00:00Z", 400),
    ("/nowhere", 404),
])
def test_bad_requests(api, path, code):
    base, _ = api
    status, _, body = get(base + path)
    assert status == code and "error" in body


def test_post_is_rejected(api):
    base, _ = api
    request = urllib.request.Request(base + "/river/evidence", data=b"{}", method="POST")
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(request, timeout=10)
    assert info.value.code == 405


def _raw_post(port, body_parts, pause=0.0, timeout=10):
    """POST over a raw socket: headers first, then each body part (after ``pause``)."""
    import socket
    import time
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(b"POST /river/evidence HTTP/1.1\r\nHost: test\r\nContent-Length: 2\r\n\r\n")
        for part in body_parts:
            time.sleep(pause)
            sock.sendall(part)
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                return b"".join(chunks)
            chunks.append(data)


def test_post_body_sent_separately_still_gets_405(api):
    """Regression: the handler used to reply without reading the body. A body arriving
    after the headers then sat unread when the socket closed, the OS sent a TCP RST and
    the client lost the 405 (ConnectionAbortedError on Windows, ~2% of urllib POSTs).
    The pause makes the client deliver the body in a separate segment, as a slow client
    or a split TCP segment would; it is the scenario, not a wait for a race."""
    base, _ = api
    port = int(base.rsplit(":", 1)[1])
    response = _raw_post(port, [b"{}"], pause=0.05)
    assert response.startswith(b"HTTP/1.0 405")
    assert b"read-only API" in response


def test_stalled_post_body_times_out_instead_of_hanging(tmp_path):
    server = create_server(make_service(tmp_path), "127.0.0.1", 0, request_timeout=0.5)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        response = _raw_post(server.server_address[1], [], timeout=5)  # body never sent
        assert response.startswith(b"HTTP/1.0 405")
    finally:
        server.shutdown()
        server.server_close()


def test_internal_error_never_returns_data(tmp_path):
    class Broken:
        def get_evidence(self, mode, as_of):
            raise RuntimeError("boom")
    provider = EvidenceProvider(Broken(), cache_seconds=0)
    from src.river_api import make_handler
    from http.server import ThreadingHTTPServer
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(provider))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, _, body = get(f"http://127.0.0.1:{server.server_address[1]}/river/evidence")
        assert status == 500 and body["status"] == "DATA_UNAVAILABLE"
        assert "river_level_m" not in body
    finally:
        server.shutdown()
        server.server_close()


def test_cache_expiry():
    calls = []

    class Service:
        def get_evidence(self, mode, as_of):
            calls.append(mode)
            return {"n": len(calls)}
    now = [0.0]
    provider = EvidenceProvider(Service(), cache_seconds=300, monotonic=lambda: now[0])
    provider.get("auto", None)
    now[0] = 299
    assert provider.get("auto", None)[0] == {"n": 1}
    now[0] = 301
    assert provider.get("auto", None)[0] == {"n": 2}
    provider.get("historical", None)
    provider.get("historical", None)
    assert calls.count("historical") == 2  # replay modes are never cached
