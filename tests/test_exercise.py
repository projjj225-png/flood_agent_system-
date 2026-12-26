import pytest
from src.exercise import Exercise, policy
from src.dashboard_service import DashboardService
from src.river_service import RiverEvidenceService


@pytest.fixture
def exercise(tmp_path,monkeypatch):
    monkeypatch.delenv("FLOOD_LLM_API_KEY", raising=False)
    monkeypatch.delenv("TOMTOM_API_KEY", raising=False)
    monkeypatch.setenv("FLOOD_LLM_ENABLED","0")
    service=RiverEvidenceService.from_file()
    original=service.resolve_path
    monkeypatch.setattr(service,"resolve_path",lambda path:tmp_path if path=="outputs/simulated_live" else original(path))
    return Exercise(DashboardService(service,state_file=tmp_path/"real.json"),":memory:")


def test_cycle(exercise):
    e=exercise
    e.control({"action":"Start","scenario":8})
    assert len(e.x["series"])==49 and e.x["eligible"]
    assert e.x["forecast"]["model"].startswith("Persistence")
    assert e.snapshot()["exercise"]["hour"]==e.snapshot()["exercise"]["hour"]==0
    for _ in range(56):
        e.advance()
        x=e.x
        assert e.doc["safety"]["real_world_authorization"]=="RESTRICTED"
        if x["hour"]==15:
            req=x["request"]["id"]
            e.control({"action":"Approve","id":req})
            assert x["request"]["status"]=="Approved"
        if x["hour"]==19:
            assert x["conflicts"] and not x["eligible"] and not x["request"]
            assert x["timeline"][-1]["trust"]<x["timeline"][-2]["trust"]
            assert x["permissions"]["Coordinator · emergency draft"]=="RESTRICT"
            with pytest.raises(ValueError):
                e.control({"action":"Approve","id":req})
        if x["hour"]==22:
            assert x["eligible"]
            e.control({"action":"Reject","id":x["request"]["id"]})
    assert [t["state"] for t in x["transitions"]]==["ALERT","EMERGENCY","RECOVERY","NORMAL"]
    assert not x["running"] and not e.d.state_file.exists()
    assert b"Rejected" in e.export()


def test_outage(exercise):
    e=exercise
    e.control({"action":"Apply","scenario":6})
    assert not e.x["eligible"] and not e.x["forecast"]
    assert e.doc["risk"]["risk_level"]=="INDETERMINATE"
    for _ in range(5):
        e.advance()
    assert e.doc["river"]["freshness"]["status"]=="STALE"
    assert policy("EMERGENCY",True,False)["Coordinator · propose evacuation"]=="BLOCK"


@pytest.mark.parametrize("scenario",range(8))
def test_inputs(exercise,scenario):
    exercise.reset(scenario,5,True)
    for _ in range(9):
        exercise.advance()
    x=exercise.x
    if scenario in (1,2,3,4):
        assert x["level"]>73.5
    if scenario==4:
        assert x["record"]["state"]=="EMERGENCY"
    if scenario==5:
        assert x["rate"]<0
    if scenario in (6,7):
        assert not x["eligible"]
