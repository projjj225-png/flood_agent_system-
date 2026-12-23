import pytest


@pytest.fixture(autouse=True)
def offline_traffic(monkeypatch):
    monkeypatch.setenv("FLOOD_LLM_ENABLED", "0")
    monkeypatch.setattr("src.traffic_integration.live_traffic",
                        lambda: {"status": "DATA_UNAVAILABLE"})


@pytest.fixture
def usable_live_traffic():
    # Fabricated provider result for offline tests of real-scope gates.
    from src.traffic_agent import SOURCE_TYPE_LIVE
    from src.traffic_integration import simulated_traffic
    from tests.test_river_service import NOW
    report = simulated_traffic("normal_flow", NOW)
    report.update(mode="live", is_simulated=False, source_type=SOURCE_TYPE_LIVE)
    return report
