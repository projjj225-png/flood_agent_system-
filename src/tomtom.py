"""Backend-only TomTom flow and incident collection for the configured road probes."""
import json
import math
import os
import sqlite3
import threading
from datetime import datetime,timezone
from pathlib import Path

import requests
from dotenv import dotenv_values
from src.traffic_agent import (TrafficAgent, LiveTrafficSource, load_config,
    distance_to_polyline_m, _parse_points, PROJECT_ROOT)

ENV=PROJECT_ROOT/".env"
CACHE=PROJECT_ROOT/"outputs/hybrid/traffic-cache.sqlite"
INCIDENTS="https://api.tomtom.com/traffic/services/5/incidentDetails"
LOCK=threading.Lock()
CATEGORIES={0:"Unknown",1:"Accident",2:"Fog",3:"Dangerous conditions",4:"Rain",5:"Ice",
            6:"Congestion",7:"Lane closure",8:"Road closure",9:"Roadworks",10:"Wind",
            11:"Flooding",14:"Breakdown"}


def credential(path=None):
    try:
        value=os.getenv("TOMTOM_API_KEY","").strip() or (dotenv_values(
            path or ENV,encoding="utf-8-sig",interpolate=False).get("TOMTOM_API_KEY") or "").strip()
        return value if value and not any(c.isspace() or c=="\x00" for c in value) else None
    except (OSError,UnicodeError):
        return None


def reason(status):
    return {401:"Invalid TomTom credential",403:"TomTom access denied for this API",
            429:"TomTom rate limit reached"}.get(status,"TomTom HTTP "+str(status))


def incidents(session,key,cfg):
    points=cfg["segments"]
    xs=[s["longitude"] for s in points]
    ys=[s["latitude"] for s in points]
    bbox=",".join(f"{v:.6f}" for v in (min(xs)-.01,min(ys)-.01,max(xs)+.01,max(ys)+.01))
    params=dict(key=key,bbox=bbox,timeValidityFilter="present",language="en-GB",
        fields="{incidents{geometry{type,coordinates},properties{iconCategory,events{description},roadNumbers,delay}}}")
    try:
        response=session.get(INCIDENTS,params=params,timeout=(4,10),allow_redirects=False)
        if response.status_code!=200:
            wait=response.headers.get("Retry-After","")
            return dict(status=reason(response.status_code),http=response.status_code,
                        retry=int(wait) if wait.isdigit() else 0,items=[])
        raw=response.json()
        if key in json.dumps(raw) or not isinstance(raw["incidents"],list):
            raise ValueError()
        items=[]
        for event in raw["incidents"]:
            geo=event["geometry"]
            coords=geo["coordinates"]
            if geo["type"]=="Point": coords=[coords]
            if geo["type"] not in ("LineString","Point") or not coords:
                raise ValueError()
            line=[(float(p[1]),float(p[0])) for p in coords]
            if any(not (-90<=a<=90 and -180<=b<=180) for a,b in line): raise ValueError()
            props=event["properties"]
            kind=props["iconCategory"]
            if type(kind)!=int: raise ValueError()
            near=[p["id"] for p in points if distance_to_polyline_m(p["latitude"],p["longitude"],line)
                  <=cfg["provider"]["incident_radius_m"]]
            descriptions=[str(e.get("description",""))[:150] for e in props.get("events") or []]
            items.append(dict(category=kind,label=CATEGORIES.get(kind,"Other"),
                description=" / ".join(descriptions)[:240],near=near,location=line[0],
                roads=[str(s)[:40] for s in props.get("roadNumbers") or []][:6]))
        return dict(status="OK",items=items,http=200)
    except requests.RequestException:
        return dict(status="Incident connection failed",items=[])
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):
        return dict(status="Invalid incident response",items=[])


def collect(key,cfg,session,clock):
    provider=cfg["provider"]
    source=LiveTrafficSource(key,zoom=provider["zoom"],timeout=(4,10),session=session)
    agent=TrafficAgent(source,cfg,clock)
    report=agent.run()
    fatal=source.last_http in (401,403,429)
    if not key or fatal or any(e["code"] in ("NETWORK_TIMEOUT","NETWORK_ERROR") for e in report["errors"]):
        inc=dict(status="Not requested",items=[])
    else:
        inc=incidents(session,key,cfg)
    count=0
    for spec in cfg["segments"]:
        s=report["segments"][spec["id"]]
        payload=agent.raw_responses.get(s["id"],{})
        flow=payload.get("flowSegmentData",{}) if isinstance(payload,dict) else {}
        coords=flow.get("coordinates") if isinstance(flow,dict) else {}
        line=_parse_points(coords.get("coordinate")) if isinstance(coords,dict) else []
        # Keep the returned line for diagnostics even when excluded from evidence.
        s["flow_response"]=bool(isinstance(flow,dict) and flow)
        s["observed_at"]=report["retrieved_at"] if s["flow_response"] else None
        road=s.get("returned_road") or {}
        valid=(s["status"]=="AVAILABLE" and not s["low_confidence"] and not s["duplicate_of"]
               and road.get("point_count",0)>=2 and road.get("match_distance_m",math.inf)<=cfg["max_match_distance_m"]
               and isinstance(s["road_closure"],bool) and s["current_speed_kmph"] is not None
               and s["free_flow_speed_kmph"] is not None and s["current_travel_time_s"] is not None
               and s["free_flow_travel_time_s"] is not None)
        s["geometry"]=line
        s["usable_flow"]=valid
        count+=int(valid)
        s["nearby_incidents"]=[i for i,v in enumerate(inc["items"]) if s["id"] in v["near"]]
        s["incident_hold"]=any(inc["items"][i]["category"] in (7,8,11) for i in s["nearby_incidents"])
        if s["status"]=="AVAILABLE" and not valid:
            s["reason"]="Check geometry, duplicate, confidence or incomplete fields"
    report["incidents"]=inc
    report["summary"]["usable_flow"]=count
    report["provider_feed"]=True
    report["source"]="TomTom Traffic Flow and Incident Details"
    if not key:
        message="Missing TomTom key. Run setup_tomtom.ps1"
    elif fatal:
        message=reason(source.last_http)
    elif inc["status"]!="OK":
        message=inc["status"] if inc["status"]!="Not requested" else "Flow connection failed"
    elif count<len(cfg["segments"]):
        message="Shared provider geometry · limited independent coverage" if any(s["duplicate_of"] for s in report["segments"].values()) else "Incomplete flow coverage"
    else:
        message="OK"
    report["provider_status"]=message
    if report["status"]=="OK" and message!="OK": report["status"]="PARTIAL"
    report["retry_seconds"]=max(source.retry_after,inc.get("retry",0),
        3600 if 429 in (source.last_http,inc.get("http")) else 0,
        60 if not key else provider["refresh_seconds"])
    return report


def cached_feed(path=CACHE,session=None,clock=lambda:datetime.now(timezone.utc),key_loader=credential):
    cfg=load_config()
    provider=cfg["provider"]
    key=key_loader()
    if not key:
        return collect(None,cfg,None,clock)
    path=Path(path)
    path.parent.mkdir(exist_ok=True,parents=True)
    with LOCK:
        db=sqlite3.connect(path)
        try:
            db.execute("CREATE TABLE IF NOT EXISTS batches(at REAL PRIMARY KEY, reserved INTEGER, until REAL, body TEXT)")
            db.execute("BEGIN IMMEDIATE")
            now=clock().timestamp()
            db.execute("DELETE FROM batches WHERE at<=? AND until<=?",(now-86400,now))
            cached=db.execute("SELECT until,body FROM batches ORDER BY at DESC LIMIT 1").fetchone()
            used=db.execute("SELECT coalesce(sum(reserved),0) FROM batches WHERE at>?",(now-86400,)).fetchone()[0]
            budget=len(cfg["segments"])+1
            if cached and cached[0]>now:
                result=json.loads(cached[1]) if cached[1] else {"status":"DATA_UNAVAILABLE","provider_status":"Refresh pending"}
                result["retry_seconds"]=max(1,math.ceil(cached[0]-now))
                result["cached"]=True
                return result
            if used+budget>provider["requests_per_24h"]:
                return dict(status="DATA_UNAVAILABLE",provider_status="Local traffic quota reached",retry_seconds=900)
            db.execute("INSERT INTO batches VALUES(?,?,?,NULL)",(now,budget,now+provider["refresh_seconds"]))
            db.commit()
            if session is None:
                with requests.Session() as client:
                    result=collect(key,cfg,client,clock)
            else:
                result=collect(key,cfg,session,clock)
            result.update(reserved_24h=used+budget,budget_24h=provider["requests_per_24h"])
            encoded=json.dumps(result,allow_nan=False)
            if key in encoded: raise ValueError("Unsafe provider response rejected")
            with db:
                db.execute("UPDATE batches SET body=?,until=? WHERE at=?",(encoded,clock().timestamp()+result["retry_seconds"],now))
            return result
        finally:
            db.close()
