"""Isolated accounting tests. No fixture outcomes enter historical validation."""
from datetime import datetime, timedelta, timezone
import sqlite3

import numpy as np
import pytest

from src.forecast_runtime_validation import mask_rain, score_methods
from src.gauge_inference import GaugeModel
from src.river_provider import ForecastLedger, observation

H=timedelta(hours=1)
NOW=datetime(2025,7,1,1,30,tzinfo=timezone.utc)


def sample(i,sim=True):
    stamp=(NOW+i*H).isoformat()
    return dict(observation(stamp,74+i*.01,stamp,sim),session="one" if sim else None)


def test_rain_mask_preserves_other_inputs():
    x=np.ones((1,12,9))
    y=mask_rain(x,(1,))
    assert np.all(y[:,:,[6,8]]==0)
    assert np.all(y[:,:,[0,1,2,3,4,5,7]]==1)
    assert np.all(x==1)


def test_no_unmatured_calibration_labels():
    times=np.array([NOW+i*H for i in range(60)])
    initial=times<times[50]
    query=times==times[50]
    errors=np.ones(60)
    errors[26:]=100
    result=score_methods(times,errors,np.ones(60),query,initial,query,24)
    assert all(width==200 for _,_,width,_ in result.values())


def test_separate_runtime_scores_and_provenance(tmp_path):
    path=tmp_path/"db"
    model=GaugeModel()
    db=sqlite3.connect(path)
    ledger=ForecastLedger(db,model)
    sim=[sample(i) for i in range(-11,1)]
    f=ledger.roll(sim,NOW,None)
    assert f["evidence_class"]=="DERIVED_FORECAST" and not f["independent"]
    assert f["input_ids"]==[r["observation_id"] for r in sim]
    assert f["rain_case"]=="B" and not any(map(any,f["rainfall"].values()))
    assert all(r["interval"] is None and r["reliability"] for r in f["rows"])
    assert f["rows"][-1]["trend"]=="Direction uncertain"
    db.close()
    db=sqlite3.connect(path)
    ledger=ForecastLedger(db,model)
    assert ledger.roll(sim,NOW,None)==f
    ledger.roll([sample(i,False) for i in range(-11,1)],NOW,None)
    for patch in (dict(unit="cm"),dict(station_id="OTHER"),dict(session="two"),
                  dict(measurement_reference="unknown"),dict(replayed=True),dict(seeded=True)):
        ledger.roll([dict(sample(1),**patch)],NOW+H,None,allow_inference=False)
    ledger.roll([sample(1),sample(1)],NOW+H,None,allow_inference=False)
    ledger.roll([sample(1)],NOW,None,allow_inference=False)
    assert ledger.performance()==[]
    for sim in (False,True):
        for _ in range(2):
            ledger.roll([sample(1,sim)],NOW+H,None,allow_inference=False)
    stats=ledger.performance()
    assert [(r["source"],r["hours"],r["n"]) for r in stats]==[("CWC",1,1),("SIMULATED",1,1)]
    assert stats[1]["mae_cm"]==pytest.approx(abs(f["rows"][0]["change_cm"]-1))
    db.close()
