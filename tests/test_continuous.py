from datetime import datetime,timezone,timedelta
import pytest
from src.continuous import acquire, Continuous
from src.hybrid import Hybrid, forcing_inputs, SETTINGS
from src.dashboard_service import DashboardService
from src.river_service import RiverEvidenceService
from src.river_simulation import realtime_weather
from src.trust_score import compute_trust_score

AT = datetime(2026,12,23,12,tzinfo=timezone.utc)


@pytest.fixture
def sensor(tmp_path,monkeypatch):
    monkeypatch.setenv("FLOOD_LLM_ENABLED","0")
    monkeypatch.setattr(Hybrid,"directory",tmp_path)
    service=RiverEvidenceService.from_file(clock=lambda:AT)
    h=Hybrid(DashboardService(service),settings=dict(SETTINGS,initial_seed=42))
    yield h
    h.db.close()


def feed(h,minute):
    when=AT+timedelta(minutes=minute)
    return h.sample(when,realtime_weather(h.sim.weather_path,when))


def test_persistence_and_no_refresh_ticks(sensor):
    h=sensor
    assert feed(h,0)
    assert h.x["eligible"] and len(h.x["series"])==577
    assert h.x["forcing"]["24h"]==2.4
    assert h.doc["trust"]["agents"]["river"]["comparison"]=="NOT_CHECKED"
    assert not feed(h,2)
    first=h.snapshot()
    assert h.snapshot()["run_id"]==first["run_id"]
    restored=Hybrid(h.d)
    assert not feed(restored,4)
    assert feed(restored,5)
    assert restored.db.execute("SELECT count(*) FROM readings").fetchone()[0]==578
    assert restored.x["series"][-2]==h.x["series"][-1]
    assert restored.x["forecast"]["origin"]==restored.x["last"]
    assert restored.doc["safety"]["real_world_authorization"]=="RESTRICTED"
    restored.db.close()


def test_simulated_gap_replay_respects_sensor_failures(sensor):
    h=sensor
    feed(h,0)
    h.control({"action":"Force","mode":"Sensor failure"})
    feed(h,30)
    h.control({"action":"Force","mode":"Ambient"})
    feed(h,225)
    readings=h.db.execute("SELECT time,level,source FROM readings ORDER BY time DESC LIMIT 577").fetchall()
    assert len(readings)==577
    assert all(datetime.fromisoformat(a[0])-datetime.fromisoformat(b[0])==timedelta(minutes=5)
               for a,b in zip(readings,readings[1:]))
    assert sum(r[2]=="SIMULATED_REPLAY" for r in readings)==43
    assert readings[39][1] is None
    restored=Hybrid(h.d)
    try:
        assert not feed(restored,225)
        assert restored.x["series"]==h.x["series"]
        assert len(restored.x["replayed"])==43
    finally:
        restored.db.close()


def test_controls(sensor):
    h=sensor
    feed(h,0)
    previous=h.doc["trust"]["score"]
    for minute,name in enumerate(["Heavy rainfall","Upstream release","Conflicting gauge","Ambient","Sensor failure"],1):
        h.control({"action":"Force","mode":name})
        feed(h,minute*5)
        if minute==1:
            assert h.doc["risk"]["risk_level"]=="HIGH"
        if minute==2:
            # One release tick affects five minutes of a three-hour trend.
            assert h.x["series"][-1][1]>h.x["series"][-2][1]
        if minute in (3,5):
            assert not h.x["eligible"] and h.doc["trust"]["score"]<previous
            assert h.doc["risk"]["risk_level"]=="INDETERMINATE"
            assert h.x["permissions"]["Coordinator · emergency draft"]=="RESTRICT"
        if minute==4:
            assert h.x["eligible"] and h.doc["trust"]["change"]>0


def test_missing_weather(sensor):
    sensor.sample(AT,None)
    assert not sensor.x["eligible"] and sensor.x["forcing"] is None
    assert sensor.doc["risk"]["risk_level"]=="INDETERMINATE"
    feed(sensor,5)
    assert sensor.x["eligible"]


def test_exclusive_scheduler(tmp_path):
    owner=acquire(tmp_path)
    with pytest.raises(RuntimeError):
        acquire(tmp_path)
    owner.close()
    acquire(tmp_path).close()


def test_old_weather_is_not_dry(sensor):
    w=realtime_weather(sensor.sim.weather_path,AT)
    _,rain=forcing_inputs(w,AT+timedelta(hours=2),"Ambient",SETTINGS)
    assert rain is None
    assert w["status"]=="OK"


def test_shared_snapshot_version(tmp_path,monkeypatch):
    monkeypatch.setenv("FLOOD_LLM_ENABLED","0")
    service=RiverEvidenceService.from_file(clock=lambda:AT)
    original=service.resolve_path
    monkeypatch.setattr(service,"resolve_path",lambda p:tmp_path/p if str(p).startswith("outputs/") else original(p))
    jobs=Continuous(DashboardService(service))
    try:
        assert feed(jobs.hybrid,0)
        doc=jobs.snapshot("hybrid")
        assert doc["snapshot_id"].startswith("hybrid-")
        doc["exercise"]["series"].clear()
        again=jobs.snapshot("hybrid")
        assert again["snapshot_id"]==doc["snapshot_id"] and len(again["exercise"]["series"])==577
        jobs.hybrid.control({"action":"Force","mode":"Sensor failure"})
        queued=jobs.snapshot("hybrid")
        assert queued["snapshot_id"]!=again["snapshot_id"]
        assert queued["run_id"]==again["run_id"]
        assert feed(jobs.hybrid,5)
        assert jobs.snapshot("hybrid")["trust"]["agents"]["river"]["comparison"]=="MISSING"
    finally:
        for item in (jobs.exercise.db,jobs.hybrid.db,jobs.db,jobs.owner):
            item.close()


def test_resume_has_exact_same_next_sample(sensor):
    from copy import deepcopy
    from src.hybrid import evolve
    feed(sensor,0)
    saved=deepcopy(sensor.x)
    restored=Hybrid(sensor.d)
    try:
        assert feed(restored,5)
        expected=evolve(saved,AT+timedelta(minutes=5),restored.x["forcing"],0,1/12)
        assert restored.x["series"][-1][1]==expected
        assert saved["rng"]==restored.x["rng"]
        assert not feed(restored,5)
        assert restored.diagnostics()["collected"]==2
        assert restored.diagnostics()["initialized"]==575
    finally:
        restored.db.close()


def test_downstream_failure_does_not_lose_observation(sensor,monkeypatch):
    feed(sensor,0)
    def fail(*args):
        raise RuntimeError("downstream")
    monkeypatch.setattr(sensor,"evaluate_tick",fail)
    with pytest.raises(RuntimeError):
        feed(sensor,5)
    latest=sensor.x["series"][-1]
    assert sensor.pending and sensor.diagnostics()["collected"]==2
    restored=Hybrid(sensor.d)
    try:
        assert restored.pending and not feed(restored,6)
        assert not restored.pending and restored.x["series"][-1]==latest
        assert restored.diagnostics()["collected"]==2
        assert feed(restored,10)
    finally:
        restored.db.close()


def test_gap_and_internal_repair(sensor):
    feed(sensor,0)
    feed(sensor,35)
    info=sensor.diagnostics()
    assert info["reconstructed"]==6 and info["last_gap"][2]==6
    assert info["missing"]==0 and info["collected"]==2
    stamp,value=sensor.x["series"][-4]
    with sensor.db:
        sensor.db.execute("DELETE FROM readings WHERE time=? AND source='SIMULATED_REPLAY'",(stamp,))
    restored=Hybrid(sensor.d)
    try:
        assert not feed(restored,36)
        assert restored.x["series"][-4]==[stamp,value]
        assert restored.diagnostics()["reconstructed"]==6
        assert restored.db.execute("SELECT count(*) FROM readings_ist WHERE time_ist='2026-12-23 18:05:00'").fetchone()==(1,)
    finally:
        restored.db.close()


def test_sustained_release_and_step_bounds(sensor):
    from src.hybrid import evolve
    x=sensor.x
    levels=[x["series"][-1][1]]
    for i in range(36):
        levels.append(evolve(x,AT+timedelta(minutes=5*i),None,SETTINGS["release_m_per_hour"],1/12))
    assert (levels[-1]-levels[0])/3>0
    assert max(abs(b-a) for a,b in zip(levels,levels[1:]))<=.011
