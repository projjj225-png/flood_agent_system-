from datetime import datetime, timedelta
import secrets
import threading
from pathlib import Path

import requests

from src.river_api import create_server
from src.river_lstm_forecast import REPORT_PATH
from src.river_sources import cache_still_valid
from tests.test_dashboard_api import dashboard


def test_expiry_wins_over_cache():
    assert not cache_still_valid({"freshness":{"status":"FRESH","age_hours":2.99,"max_age_hours":3}},60)


def test_manual_route_against_archived_cwc_window(tmp_path,monkeypatch):
    import pytest
    raw = Path(__file__).resolve().parents[1] / "data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv"
    if not raw.is_file():
        pytest.skip("Requires the local CWC export documented in README.md")
    if not REPORT_PATH.exists():
        pytest.skip("Requires trained checkpoint")
    dash = dashboard(tmp_path)
    # Isolated replay at the actual measurement hour, never a live submission.
    from src.hydro_analysis import load_analysis_inputs
    dash.analysis_loader = load_analysis_inputs
    run = dash.historical_forecast()
    time = datetime.fromisoformat(run["origin"])
    dash.service.clock = lambda: time
    token = secrets.token_hex(32)
    monkeypatch.setenv("GAUGE_TOKEN",token)
    body = {"station_id":"UPPER_ANICUT","operator":"offline test",
            "source_reference":"CWC Upper Anicut 2021-25 historical export", "observations":[
                {"observed_at":o["time"],"level_m":o["level_m"]} for o in run["observations"]]}
    server = create_server(dash.service,port=0,dashboard=dash)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/dashboard/manual-gauge"
    headers = {"Authorization":"Bearer "+token}
    try:
        assert requests.post(url,json=body,timeout=10).status_code==403
        r = requests.post(url,json=body,headers=headers,timeout=15)
        assert r.status_code==200, r.text
        assert r.json()["authorizes_actions"] is False
        assert all(p["data_source"].startswith("MANUAL") for p in r.json()["live"])
        dash.service.clock = lambda: time+timedelta(hours=4)
        assert requests.post(url,json=body,headers=headers,timeout=10).status_code==400
    finally:
        server.shutdown()
        server.server_close()
