from datetime import timedelta
import json
import pytest
import requests
from src.tomtom import cached_feed,collect,credential,INCIDENTS
from src.traffic_integration import assess_traffic
from tests.test_traffic_agent import CONFIG, NOW, FakeResponse, flow, point_of


class Transport:
    def __init__(self,status=200,items=None):
        self.status=status
        self.items=items or []
        self.calls=0

    def get(self,url,**kwargs):
        self.calls+=1
        if url==INCIDENTS:
            assert kwargs["params"]["timeValidityFilter"]=="present"
            result=FakeResponse(self.status,{"incidents":self.items})
            result.headers={}
            return result
        spec=next(s for s in CONFIG["segments"] if point_of(s["id"]) in url)
        return FakeResponse(200,flow(at=spec))


def test_private_load(tmp_path,monkeypatch):
    monkeypatch.delenv("TOMTOM_API_KEY",raising=False)
    path=tmp_path/".env"
    path.write_text("TOMTOM_API_KEY=example-only\nFLOOD_LLM_API_KEY=unrelated")
    assert credential(path)=="example-only"
    assert credential(tmp_path/"absent") is None


def test_cache_and_quota(tmp_path):
    session=Transport()
    db=tmp_path/"cache"
    def get(at):
        return cached_feed(db,session,lambda:at,lambda:"example-only")
    first=get(NOW)
    assert session.calls==8 and first["summary"]["usable_flow"]==7
    assert assess_traffic(first,"real",NOW)["all_routes_usable"]
    assert get(NOW+timedelta(minutes=12))["cached"] and session.calls==8
    assert get(NOW+timedelta(minutes=16))["reserved_24h"]==16 and session.calls==16
    assert "example-only" not in json.dumps(first)
    assert b"example-only" not in db.read_bytes()
    assert not assess_traffic(first,"real",NOW+timedelta(hours=2))["all_routes_usable"]


def test_proximity_not_a_confirmed_closure():
    s=CONFIG["segments"][0]
    item={"geometry":{"type":"Point","coordinates":[s["longitude"],s["latitude"]]},
          "properties":{"iconCategory":8,"events":[{"description":"Road closed"}]}}
    result=collect("example-only",CONFIG,Transport(items=[item]),lambda:NOW)
    assert result["segments"][s["id"]]["road_closure"] is False
    view=assess_traffic(result,"real",NOW)
    assert not view["all_routes_usable"] and not view["blocked_routes"]
    assert "NEARBY_INCIDENT_REQUIRES_REVIEW" in view["reasons"]


@pytest.mark.parametrize("status",[401,403,429,503])
def test_incident_failure_restricts_routes(status):
    result=collect("example-only",CONFIG,Transport(status),lambda:NOW)
    assert result["status"]=="PARTIAL" and not assess_traffic(result,"real",NOW)["all_routes_usable"]
    if status==429: assert result["retry_seconds"]>=3600


def test_network_error_no_echo():
    class Fail:
        def get(self,*args,**kwargs):
            raise requests.ConnectionError("example-only")
    report=collect("example-only",CONFIG,Fail(),lambda:NOW)
    assert report["status"]=="DATA_UNAVAILABLE"
    assert "example-only" not in json.dumps(report)


def test_shared_openlr_when_speeds_differ():
    class Shared(Transport):
        def get(self,url,**kwargs):
            if url==INCIDENTS:
                return super().get(url,**kwargs)
            s=next(s for s in CONFIG["segments"] if point_of(s["id"]) in url)
            i=CONFIG["segments"].index(s)
            return FakeResponse(200,flow(at=s,current=40+i,openlr="same" if i in (1,2) else str(i)))
    report=collect("example-only",CONFIG,Shared(),lambda:NOW)
    view=assess_traffic(report,"real",NOW)
    assert report["summary"]["usable_flow"]==6
    assert view["coverage"]["EVAC_PRIMARY_NH81"]["verified"]==3
    assert view["coverage"]["EVAC_ALTERNATE_INLAND"]["verified"]==5
    assert not view["all_routes_usable"]
