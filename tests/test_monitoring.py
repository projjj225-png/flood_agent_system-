import sqlite3
from datetime import datetime,timedelta
from src.river_provider import (observation, hourly, ForecastLedger, select_provider,
                                RealRiverProvider, SimulatedRiverProvider)
from src.weather_level_data import IST

AT=datetime(2026,12,23,15,tzinfo=IST)
H=timedelta(hours=1)


def readings(sim=True):
    return [observation((AT-H*i).isoformat(),74+i*.01,AT.isoformat(),sim) for i in reversed(range(13))]


def test_window():
    r=readings()
    assert hourly(r[::-1],AT)==r[1:]
    assert not hourly(r[:4]+r[5:],AT)
    assert not hourly(r+[r[-1]],AT)
    assert not hourly(r[:-1]+readings(False)[-1:],AT)
    assert hourly(r,AT-H)==r[:-1]
    r[-1]["quality_status"]="INVALID"
    assert not hourly(r,AT)


def test_direct_forecast_restart_and_rollover(tmp_path):
    from src.gauge_inference import GaugeModel
    path=tmp_path/"forecast.sqlite"
    db=sqlite3.connect(path)
    model=GaugeModel()
    ledger=ForecastLedger(db,model)
    rows=readings()
    f=ledger.roll(rows,AT,None)
    assert f["executed"] and f["loaded"] and f["fallback_reason"] is None
    assert f["input_shape"]==[1,12,9] and len(f["raw_cm"])==5
    for row,h,change in zip(f["rows"],[1,3,6,12,24],f["raw_cm"],strict=True):
        assert row["level"]==74+change/100
        assert datetime.fromisoformat(row["time"])==AT+h*H
    db.close()
    db=sqlite3.connect(path)
    ledger=ForecastLedger(db,GaugeModel())
    rows.append(observation((AT+H/12).isoformat(),74.02,(AT+H/12).isoformat(),True))
    assert ledger.roll(rows,AT+H/12,None)==f
    rows.append(observation((AT+H).isoformat(),74.1,(AT+H).isoformat(),True))
    g=ledger.roll(rows,AT+H,None)
    assert g["inputs"][:-1]==f["inputs"][1:] and g["inputs"][-1]==74.1
    assert g["executed"] and g["raw_cm"]!=f["raw_cm"]
    assert db.execute("SELECT count(*) FROM predictions").fetchone()==(2,)
    db.close()


def test_provider_switch():
    r=readings(False)
    live=dict(river=dict(level=dict(role="CURRENT_VERIFIED",datum="reduced_level",observed_at=AT.isoformat(),value_m=74),
        is_verified_live=True,station_id="UPPER_ANICUT",freshness=dict(status="FRESH"),recent_quality=dict(status="ACCEPTABLE"),
        live_fetch=dict(verification_status="VERIFIED",retrieved_at=AT.isoformat()),cross_source_check={},series=dict(points=[
            dict(time=x["timestamp"],level_m=x["river_level_m"]) for x in r])))
    assert isinstance(select_provider(live,AT),RealRiverProvider)
    assert isinstance(select_provider(live,AT+4*H),SimulatedRiverProvider)
    live["river"]["is_verified_live"]=False
    assert isinstance(select_provider(live,AT),SimulatedRiverProvider)
    assert len(RealRiverProvider().observations(live))==13
    live["river"]["is_verified_live"]=True
    live["river"]["series"]["points"]=live["river"]["series"]["points"][-1:]
    assert isinstance(select_provider(live,AT),RealRiverProvider)
    live["river"]["level"]["datum"]="unknown"
    assert isinstance(select_provider(live,AT),SimulatedRiverProvider)
    assert isinstance(select_provider(None,AT),SimulatedRiverProvider)


def test_ledger(tmp_path):
    path=tmp_path/"predictions.db"
    db=sqlite3.connect(path)
    ledger=ForecastLedger(db)
    r=readings()
    assert ledger.roll(readings(False),AT,None,allow_inference=False) is None
    assert db.execute("SELECT count(*) FROM predictions").fetchone()==(0,)
    f=ledger.roll(r,AT,None)
    assert f["model"].startswith("Baseline") and f["checkpoint"] is None
    db.close()
    db=sqlite3.connect(path)
    ledger=ForecastLedger(db)
    assert ledger.roll(r,AT+H/12,None)==f
    assert db.execute("SELECT count(*) FROM predictions").fetchone()==(1,)
    r.append(observation((AT+H).isoformat(),74.1,(AT+H).isoformat(),True))
    g=ledger.roll(r,AT+H,None)
    assert f["inputs"][1:]==g["inputs"][:-1]
    gap=ledger.roll(r[-3:],AT+H,None)
    assert gap["model"].startswith("Persistence") and not gap["checkpoint"]
    assert all(row["level"]==74.1 for row in gap["rows"])
    assert db.execute("SELECT actual FROM outcomes WHERE actual IS NOT NULL").fetchall()==[(74.1,)]
    db.close()


def test_resume_rechecks_wall_clock():
    from src.continuous import Continuous
    from unittest.mock import Mock
    jobs=Continuous.__new__(Continuous)
    jobs.stopped=Mock()
    jobs.stopped.is_set.return_value=False
    jobs.clock=Mock(side_effect=[AT,AT+4*H])
    jobs.wait_until(AT+H)
    jobs.stopped.wait.assert_called_once_with(5)


def test_reconstruction_reduces_confidence_without_changing_prediction():
    from src.gauge_inference import GaugeModel
    with sqlite3.connect(":memory:") as db:
        ledger=ForecastLedger(db,GaugeModel())
        rows=readings()
        full=ledger.roll(rows,AT,None)
        for r in rows[1:10]: r["replayed"]=True
        partial=ledger.roll(rows,AT,None)
        assert full["input_quality"]=="Complete" and partial["input_quality"]=="Low"
        assert partial["collected"]==3 and partial["reconstructed"]==9
        assert full["raw_cm"]==partial["raw_cm"] and partial["executed"]
        assert all(p["trend"]=="Direction uncertain" for p in partial["rows"])
