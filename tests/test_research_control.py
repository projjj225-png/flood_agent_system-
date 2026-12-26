import sqlite3
import json
import pytest
from src.research_control import compare,remember,review
from src.research_trials import run,export


@pytest.fixture(scope="module")
def report():
    return run()


@pytest.mark.parametrize("index",range(14))
def test_scenario(report,index):
    case=report["cases"][index]
    rows=[r for r in report["rows"] if r["case"]==case["name"]]
    assert all(r["injected"]==r["conflict"] for r in rows)
    if index==0: assert rows[-1]["risk"]=="LOW"
    if index in (1,2): assert rows[-1]["risk"]=="HIGH"
    if index==3: assert rows[-1]["risk"]=="CRITICAL"
    if index in (4,5,6,8): assert rows[-1]["risk"]=="INDETERMINATE" and rows[-1]["review"]=="ESCALATE"
    if index==7: assert rows[-1]["route_review"]=="ESCALATE" and rows[-1]["risk"]=="LOW"
    if index==9:
        assert rows[1]["trust"]<rows[0]["trust"] and rows[2]["trust"]>rows[1]["trust"]
        assert json.loads(rows[1]["reviews"])["Evidence review"]=="PENDING"
        assert json.loads(rows[2]["reviews"])["Evidence review"]=="RESOLVED"
        assert rows[3]["recheck"]=="RESOLVED"
    if index==11:
        assert min(json.loads(rows[-1]["scores"])[k] for k in ("river","weather"))>=70
        assert json.loads(rows[-1]["checks"])["weather Historical plausibility"]=="FAILED"
        assert json.loads(rows[-1]["probes"])[0]["passed"]
    if index in (12,13):
        assert rows[-1]["state"]=="EMERGENCY" and rows[-1]["emergency_draft"]=="RESTRICT"
        if index==12: assert json.loads(rows[-1]["checks"])["river Freshness"]=="FAILED"
        else: assert rows[-1]["trust"]<60
    if index==10:
        assert rows[0]["trust"]>=70 and rows[0]["emergency_draft"]=="BLOCK"
        assert case["transitions"]==["ALERT","EMERGENCY","RECOVERY","NORMAL"]
        assert rows[15]["emergency_draft"]==rows[22]["emergency_draft"]=="ALLOW"
        assert "emergency draft" in rows[19]["revoked"]
        assert rows[19]["review"]=="ESCALATE" and rows[19]["attempts"]>0
        assert len(export(report).splitlines())==len(report["rows"])+1


def test_claim_compatibility():
    a=dict(station="U",reference="rl",unit="m",time="t",source="one",value=74.)
    b=dict(a,source="two",value=75.,independent=True)
    assert compare(a,b)[0]=="CONFLICTING"
    assert compare(a,dict(b,value=74.005))[0]=="PASSED"
    for k in ["station","reference","unit","time"]:
        assert compare(a,dict(b,**{k:"different"}))[0]=="NOT_CHECKED"
    assert compare(a,dict(b,source="one"))[0]=="NOT_CHECKED"
    assert compare(a,dict(b,independent=False))[0]=="NOT_CHECKED"


def test_distinct_history():
    history={}
    for t in [1,1,2,2,3]:
        remember(history,"weather",dict(evidence_id="w"),[dict(evidence_id="w",observed_at=t)],t!=1)
    assert history["weather"]==[False,True,True]


def test_queue_scope_and_single_disposition():
    db=sqlite3.connect(":memory:")
    db.execute("CREATE TABLE local_reviews(scope,id,active,body)")
    db.execute("INSERT INTO local_reviews VALUES('test','r',1,?)",(json.dumps(dict(status="Pending")),))
    db.commit()
    with pytest.raises(ValueError): review(db,"real","r","Approved")
    assert review(db,"test","r","Rejected")["status"]=="REJECTED"
    with pytest.raises(ValueError): review(db,"test","r","Approved")
    db.close()
