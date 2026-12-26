"""Offline mathematical checks. Fixtures here are never included in reported scores."""
from datetime import datetime, timedelta, timezone
import sqlite3
import numpy as np
from src.lstm_validation import intervals, metrics, crossings
from src.rolling_forecast import features, targets
from src.river_provider import ForecastLedger, observation
from src.gauge_inference import GaugeModel


def test_past_only_and_masks():
    x = np.arange(12,dtype=float)
    g = [[None]*12,[0]*12]
    original = features(x,g)
    x[9:] += 100
    g[0][-1] = 8
    assert features(x,g)[:9]==original[:9]
    assert original[0]==[0,0,0,0,0,0,0,0,1]
    assert original[8][2]==2.5 and original[8][4]==8


def test_boundary_masks():
    now = datetime.now(timezone.utc)
    result = targets(np.ones((1,5)),[now],now+timedelta(hours=6))
    assert np.isfinite(result).tolist()==[[True,True,True,False,False]]


def test_undefined_metrics():
    x = np.ones(10)
    a = metrics(x,x,x,intervals([0]*10))
    assert a["r2"] is None and a["mae_skill_pct"] is None and a["coverage_pct"]==100
    assert intervals([0]*8) is None
    assert crossings(x,x,x,2)["recall"] is None


def test_ledger_outcome_source_matching():
    now = datetime(2025,8,2,6,30,tzinfo=timezone.utc)
    def row(i,sim):
        ts = (now+timedelta(hours=i)).isoformat()
        return observation(ts,74+i*.002,ts,sim)
    with sqlite3.connect(":memory:") as db:
        ledger = ForecastLedger(db,GaugeModel())
        f = ledger.roll([row(i,False) for i in range(-11,1)],now,None)
        assert f["executed"]
        ledger.roll([row(1,True)],now+timedelta(hours=1),None,allow_inference=False)
        assert db.execute("SELECT count(actual) FROM outcomes").fetchone()==(0,)
        ledger.roll([row(1,False)],now+timedelta(hours=1),None,allow_inference=False)
        error, = db.execute("SELECT error FROM outcomes WHERE actual IS NOT NULL").fetchone()
        assert abs(error-(f["rows"][0]["level"]-74.002))<1e-8
