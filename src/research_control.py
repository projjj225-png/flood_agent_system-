"""Decision-specific gates layered on the existing deterministic workflow."""
import json
import math
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def config(name):
    return json.loads((ROOT/"config"/(name+".json")).read_text())

CFG=config("research_policy")
QC=config("river_qc")["UPPER_ANICUT"]
TOL=config("river_agent")["cross_check"]["tolerance_m"]
REPORT=ROOT/"outputs/river_lstm/rolling_final/report.json"
ERRORS=json.loads(REPORT.read_text())["windows"]["12"]["metrics"] if REPORT.exists() else {}
ALL=("NORMAL","ALERT","EMERGENCY","RECOVERY")
RIVER=("river",)
HYDRO=("river","weather")
ROUTES=HYDRO+("traffic",)
RULES=[
 ("River","monitor","monitor",(),ALL),
 ("Weather","monitor","monitor",(),ALL),
 ("Traffic","monitor","monitor",(),ALL),
 ("Reviewer","collect evidence","monitor",(),ALL),
 ("Reviewer","reverify","monitor",(),ALL),
 ("River","forecast","forecast",RIVER,ALL),
 ("Coordinator","monitoring report","hydro",HYDRO,ALL),
 ("River","increase sampling","monitor",(),("ALERT","EMERGENCY")),
 ("Weather","advisory draft","advisory",HYDRO,("ALERT","EMERGENCY")),
 ("Traffic","assess routes","routes",ROUTES,("ALERT","EMERGENCY")),
 ("Coordinator","emergency draft","advisory",HYDRO,("EMERGENCY",)),
 ("Coordinator","propose evacuation","proposal",ROUTES,("EMERGENCY",)),
 ("Coordinator","resource proposal","proposal",HYDRO,("EMERGENCY",)),
 ("River","monitor recession","hydro",RIVER,("RECOVERY",)),
 ("Reviewer","recovery assessment","advisory",HYDRO,("RECOVERY",)),
 ("Traffic","infrastructure review","routes",ROUTES,("RECOVERY",))]
SCOPES=("Evidence review","Route verification","Scientific assessment review","Emergency action approval")


def remember(history,name,agent,records,passed):
    """One history entry per source observation, including validation failures."""
    r=next((v for v in records if v["evidence_id"]==agent.get("evidence_id")),{})
    stamp=r.get("observed_at") or r.get("retrieved_at")
    token=[stamp,passed] if stamp else [None,False]
    seen=history.setdefault("_last",{})
    if seen.get(name)==token:
        return
    if stamp and seen.get(name,[None])[0]==stamp and history.get(name):
        history[name]=history[name][:-1]
    history[name]=history.get(name,[])[-11:]+[passed]
    seen[name]=token


def compare(a,b,tolerance=TOL):
    for key in ("station","reference","unit","time"):
        if not a.get(key) or a[key]!=b.get(key):
            return "NOT_CHECKED",None,"Incompatible "+key
    if not a.get("source") or not b.get("source") or a["source"]==b["source"] or not b.get("independent"):
        return "NOT_CHECKED",None,"Independence unavailable"
    if not all(number(p.get("value")) for p in (a,b)):
        return "UNAVAILABLE",None,"Missing numeric observation"
    diff=round(abs(a["value"]-b["value"]),8)
    return ("CONFLICTING" if diff>tolerance else "PASSED"),diff,f"Difference {diff} m, tolerance {tolerance} m"


def number(v):
    return type(v) in (float,int) and math.isfinite(v)


def inspect(d,previous,testing,tolerance=TOL):
    agents=d["trust"]["agents"]
    records=d["evidence_layer"]["records"]
    matrix=[]
    observations={}
    conflicts=[]
    for name,a in agents.items():
        rec=next((r for r in records if r["evidence_id"]==a.get("evidence_id")),{})
        eid=rec.get("evidence_id")
        stamp=rec.get("observed_at") or rec.get("retrieved_at")
        before=previous.get(name,{})
        f=a["factors"]
        def check(label,value,expected,result,reason):
            if isinstance(result,bool):
                result="PASSED" if result else "FAILED"
            if not a.get("present"):
                result,reason="UNAVAILABLE","No usable source observation"
            matrix.append(dict(agent=name,check=label,observed=value,expected=expected,result=result,reason=reason,id=eid))
        for k,title in (("provenance","Source provenance"),("timestamps","Timestamp validity"),("freshness","Freshness"),("completeness","Completeness")):
            score=f[k]["score"]
            verdict=bool(a.get("fresh")) if k=="freshness" else score>0 if k=="provenance" else "DEGRADED" if 0<score<100 else score==100
            check(title,rec.get("evidence_class") if k=="provenance" else stamp if k in ("timestamps","freshness") else score,
                  {"provenance":"Traceable source","timestamps":"Valid clock and offset","freshness":"Within source limit","completeness":"100%"}[k],verdict,f[k]["explanation"])
        v=rec.get("value") or {}
        if name=="river":
            value=v.get("river_level_m")
            valid=number(value) and value not in QC["invalid_values_m"] and "SENSOR_OFFLINE" not in a["reasons"]
            plausible=valid and QC["valid_min_m"]<=value<=QC["valid_max_m"]
            limit=QC["max_jump_m"]
            expectation=f'{QC["valid_min_m"]}–{QC["valid_max_m"]} m, CWC QC'
        elif name=="weather":
            current=(d.get("weather",{}).get("current") or {}).get("values") or {}
            value=current.get("precipitation")
            temp=current.get("temperature_2m")
            valid=number(value) and value>=0 and number(temp)
            lo,hi=CFG["temperature_range_c"]
            plausible=valid and lo<=temp<=hi and value<=CFG["precipitation_limit_mm"]
            limit=CFG["weather_jump_mm"]
            expectation=f"Prototype bounds {lo}–{hi} °C and precipitation ≤ {CFG['precipitation_limit_mm']} mm"
        else:
            routes=d["monitoring"]["traffic"]["assessment"].get("routes") or {}
            value=sum(status=="BLOCKED" for status in routes.values())
            valid=bool(routes) and f["quality"]["score"]==100
            plausible=valid and 0<=value<=len(routes)
            limit=0
            expectation="Validated route count and segment checks"
        observations[name]=dict(time=stamp,value=value,id=eid)
        if name=="weather":
            observations[name]["temperature"]=temp
            if number(temp) and number(before.get("temperature")):
                change=abs(temp-before["temperature"])
                check("Temperature change",round(change,2),f"≤ {CFG['temperature_jump_c']} °C",
                      "DEGRADED" if change>CFG["temperature_jump_c"] else "PASSED","Compared with previous model output")
        check("Numeric validity",value,"Valid primary measurements",valid,"QC, finite values and provider validation")
        check("Historical plausibility",value,expectation,plausible if name=="river" else "NOT_CHECKED" if plausible else "FAILED",
              "Historical station bounds" if name=="river" else "Only domain limits available, no independent historical reference")
        prior=before.get("time")
        comparable=bool(prior and stamp and number(value) and number(before.get("value")))
        duplicate=comparable and stamp==prior
        delta=round(abs(value-before["value"]),5) if comparable else None
        check("Duplicate detection",stamp,"Distinct timestamp","CONFLICTING" if duplicate and delta else "DEGRADED" if duplicate else "PASSED" if comparable else "NOT_CHECKED",
              "Same timestamp with changed value" if duplicate and delta else "Repeated sample, no trust credit" if duplicate else "Compared to preceding observation" if comparable else "No comparable prior sample")
        check("Temporal consistency",stamp,"No time reversal",datetime.fromisoformat(stamp)>=datetime.fromisoformat(prior) if comparable else "NOT_CHECKED",prior or "No prior timestamp")
        check("Sudden change",delta,f"Absolute change ≤ {limit}","NOT_CHECKED" if not comparable or duplicate else "DEGRADED" if delta>limit else "PASSED",
              "Change in blocked route count" if name=="traffic" else "Difference from preceding reading")
        verdict,diff,why="NOT_CHECKED",None,"No independent compatible observation. Context and forecasts excluded."
        if name=="river":
            for other in records:
                if other["kind"]!="RIVER_LEVEL_COMPARISON":
                    continue
                sensor=other["value"].get("instrument")
                # Attested instrument records may arrive without a separate conflict list.
                # Evaluate each instrument once and retain the strongest contradiction.
                candidates=([dict(affects_current_evidence=True,observed_at=sensor.get("time"),
                                  other_m=sensor.get("value"))] if sensor else
                            other["value"].get("conflicting_readings",[]))
                for item in candidates:
                    if not item["affects_current_evidence"]:
                        continue
                    primary=dict(station=rec.get("location",{}).get("station_id"),unit=v.get("unit"),reference=v.get("datum"),
                                 time=stamp,value=value,source="CWC" if sensor else eid)
                    secondary=dict(station=other["location"].get("station_id"),time=item["observed_at"],
                                   unit="m",reference="reduced_level" if testing else None,source=other["evidence_id"],
                                   value=item["other_m"],independent=testing)
                    result=compare(primary,sensor or secondary,tolerance)
                    if result[0]!="CONFLICTING" and (verdict in ("CONFLICTING","DEGRADED") or verdict=="PASSED" and result[0]!="PASSED"):
                        continue
                    verdict,diff,why=result
                    resolved=d["river"]["reverification"].get("outcome")=="RESOLVED"
                    if verdict=="CONFLICTING":
                        conflicts.append(dict(id=uuid.uuid4().hex,claim="River level",time=stamp,primary=eid,
                            secondary=other["evidence_id"],difference=diff,status="Resolved on recheck" if resolved else "Unresolved",
                            attempts=d["river"]["reverification"].get("attempts",0),test=testing))
                        if resolved:
                            verdict,why="DEGRADED","Initial conflict resolved by third test source"
            if a.get("comparison")=="SIMULATED_AGREEMENT":
                why="Test sensors agree. No independent real verification."
        if verdict=="NOT_CHECKED" and not testing and name=="river" and a.get("comparison")=="CONSISTENT":
            why="Configured source consistency only. Independence not established."
        check("Independent corroboration",diff,"Distinct compatible source",verdict,why)
        check("Conflict detection",a.get("comparison"),"No incompatible claims",
              "CONFLICTING" if a.get("comparison")=="CONFLICT" else verdict,why)
    return matrix,observations,conflicts


def outlook(d,forecast):
    thresholds=d["river"]["thresholds"]
    level=d["river"]["level"].get("value_m")
    limits={k:thresholds.get(k+"_level_m") for k in ("warning","danger")}
    distances={k:round(v-level,4) if number(v) and number(level) else None for k,v in limits.items()}
    rows=[]
    for row in (forecast or {}).get("rows",[]):
        h=row["hours"]
        y=row["level"]
        mae=ERRORS.get(str(h),{}).get("LSTM",{}).get("mae_m") if forecast.get("checkpoint")=="LSTM_12.pt" else None
        def crossing(t):
            if not number(t): return "Threshold unavailable"
            if y>=t: return "At or above"
            if mae and y+mae>=t: return "Within one MAE"
            return "Below"
        base=row.get("persistence",level)
        direction=row.get("trend","Unavailable") if number(base) else "Unavailable"
        rows.append(dict(hours=h,level=y,mae=mae,direction=direction,**{k:crossing(t) for k,t in limits.items()}))
    hourly=[p["precipitation_mm"] for p in d["weather"].get("hourly",[]) if p["kind"]=="FORECAST"][:24]
    return dict(distances=distances,limits=limits,rate=d["river"]["trend"].get("rate_of_change_m_per_hour"),
        current=d["weather"].get("current",{}).get("values",{}).get("precipitation"),
        future=round(sum(hourly),2) if len(hourly)==24 and all(map(number,hourly)) else None,
        rows=rows,model=(forecast or {}).get("model"),missing=d["risk"].get("missing_data",[]))


def controls(d,forecast,eligible,routes,testing,matrix,policy=CFG):
    agents=d["trust"]["agents"]
    state=d["state"]["persisted"].get("state")
    valid={n:bool(a.get("valid") and a.get("fresh") and a.get("comparison") not in ("CONFLICT","MISSING","INVALID")) for n,a in agents.items()}
    for row in matrix:
        if row["result"] in ("FAILED","CONFLICTING"): valid[row["agent"]]=False
    hydro=eligible and all(valid[n] for n in HYDRO)
    usable=routes and valid["traffic"] and agents["traffic"]["score"]>=policy["trust"]["routes"]
    corroborated=testing and agents["river"].get("comparison")=="SIMULATED_AGREEMENT" or any(
        r["check"]=="Independent corroboration" and r["agent"]=="river" and r["result"]=="PASSED" for r in matrix)
    rules=[]
    def add(agent,cap,key,decision,reason,group="review",required=0,actual=None,names=(),state_ok=True):
        rules.append(dict(agent=agent,capability=cap,key=key,decision=decision,reason=reason,group=group,
            actual=actual,required=required,evidence=", ".join(names) or "Collection or review",
            approval=group in ("review","proposal"),state_ok=state_ok))
    for agent,cap,group,names,states in RULES:
        actual=min((agents[k]["score"] for k in names),default=None)
        threshold=policy["trust"][group]
        failures=[k+" invalid, stale or conflicting" for k in names if not valid[k]]
        if names and actual<threshold: failures.append(f"Trust {actual} below {threshold}")
        if group=="forecast" and not (forecast or {}).get("checkpoint"): failures.append("Missing model or valid hourly inputs")
        if len(names)>1 and not hydro: failures.append("Hydrological evidence ineligible")
        if "traffic" in names and not usable: failures.append("Usable routes missing")
        if group=="proposal" and not corroborated: failures.append("Gauge corroboration required")
        state_ok=states==ALL or state in states
        decision="RESTRICT" if failures else "BLOCK" if not state_ok else "ESCALATE" if group=="proposal" else "ALLOW"
        if not state_ok: failures.append("Requires "+" or ".join(states))
        add(agent,cap,agent+" · "+cap,decision," · ".join(failures) or (
            "Mandatory human review" if group=="proposal" else "Applicable conditions met"),group,threshold,actual,names,state_ok)
    for cap,agent,needed,why in zip(SCOPES,("Reviewer","Traffic","Reviewer"),(
            not hydro,not usable,d["risk"].get("requires_human_review") and
            (usable or any(not s.startswith("TRAFFIC") for s in d["risk"].get("human_review_reasons",[])))),
            ("Conflicting or insufficient evidence","Route evidence unavailable or unsafe","Risk assessment requires scientific review")):
        add(agent,cap,cap,"ESCALATE" if needed else "ALLOW",why if needed else "Available in all states")
    proposal=next(r for r in rules if r["capability"]=="resource proposal")
    add("Coordinator",SCOPES[-1],SCOPES[-1],proposal["decision"],proposal["reason"],
        "review",proposal["required"],proposal["actual"],HYDRO,proposal["state_ok"])
    add("Coordinator","Real alerts and evacuation","Real alerts and evacuation","BLOCK","Local research only","external")
    return rules,dict(hydrology=hydro,routes=usable,overall=d["trust"]["score"],
        hydro_trust=min(agents[n]["score"] for n in HYDRO),route_trust=agents["traffic"]["score"])


def review(db,scope,request,status):
    status=str(status).upper()
    if status not in ("APPROVED","REJECTED"): raise ValueError("Invalid disposition")
    with db:
        row=db.execute("SELECT body FROM local_reviews WHERE scope=? AND id=? AND active=1",(scope,request)).fetchone()
        if not row or json.loads(row[0])["status"].upper()!="PENDING": raise ValueError("Request expired or reviewed")
        item=json.loads(row[0])
        item.update(status=status,decision=status,decided_at=datetime.now().astimezone().isoformat())
        db.execute("UPDATE local_reviews SET body=? WHERE id=?",(json.dumps(item),request))
    return item


def apply_control(d,db,scope,forecast,eligible,routes,testing=False,profile=None):
    stamp=d["generated_at"]
    db.execute("CREATE TABLE IF NOT EXISTS control_log(scope TEXT,kind TEXT,stamp TEXT,body TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS local_reviews(scope TEXT,id TEXT PRIMARY KEY,active INTEGER,body TEXT)")
    def log(kind,body):
        db.execute("INSERT INTO control_log VALUES(?,?,?,?)",(scope,kind,stamp,json.dumps(body)))
    def recent(kind,n=40):
        return [json.loads(r[0]) for r in db.execute("SELECT body FROM control_log WHERE scope=? AND kind=? ORDER BY rowid DESC LIMIT ?",(scope,kind,n))]
    previous=(recent("snapshot",1) or [{}])[0]
    same=previous.get("run")==d["run_id"]
    prior=previous.get("prior" if same else "observations",{})
    matrix,observations,conflicts=inspect(d,prior,testing)
    if profile is not None: profile["detection"]=time.perf_counter()
    rules,quality=controls(d,forecast,eligible,routes,testing,matrix)
    ids=[r["id"] for r in observations.values() if r["id"]]
    against=[r["secondary"] for r in conflicts]
    changes=[]
    scores={}
    for name,a in d["trust"]["agents"].items():
        factors={k:v["contribution"] for k,v in a["factors"].items()}
        factors["history"]=a.get("history_adjustment",0)
        factors["provenance"]=round(factors["provenance"]-factors["history"],4)
        factors["conflict"]=-a.get("penalty",0)
        factors["cap"]=round(a["score"]-sum(factors.values()),4)
        before=previous.get("scores",{}).get(name,{})
        prev=before.get("previous") if same else before.get("current")
        changed=[k for k,v in factors.items() if v!=before.get("factors",{}).get(k)]
        scores[name]=dict(current=a["score"],previous=prev,delta=None if prev is None else round(a["score"]-prev,2),
                          maximum=a.get("maximum",100),
                          factors=factors,reason=before.get("reason") if same else ", ".join(changed) or "Unchanged")
    lookup={r["key"]:r for r in rules}
    with db:
        for r in rules:
            p=previous.get("rules",{}).get(r["key"])
            r["previous"]=p["decision"] if p else None
            if p and p["decision"]!=r["decision"]:
                change=dict(agent=r["agent"],capability=r["capability"],time=stamp,previous=p["decision"],
                    decision=r["decision"],before=p["actual"],after=r["actual"],evidence=ids+against,reason=r["reason"],
                    revoked=p["decision"] in ("ALLOW","ESCALATE") and r["decision"] in ("BLOCK","RESTRICT"))
                log("permission",change)
                changes.append(change)
        if profile is not None: profile["permission"]=time.perf_counter()
        if not same:
            for conflict in conflicts: log("conflict",conflict)
            if d["trust"]["agents"]["river"].get("comparison") in ("SIMULATED_AGREEMENT","CONSISTENT") and quality["hydrology"]:
                for rid,body in db.execute("SELECT rowid,body FROM control_log WHERE scope=? AND kind='conflict'",(scope,)).fetchall():
                    row=json.loads(body)
                    if row["status"]=="Unresolved":
                        row.update(status="Superseded by new agreement",closed=stamp)
                        db.execute("UPDATE control_log SET body=? WHERE rowid=?",(json.dumps(row),rid))
        if not same or changes:
            log("snapshot",dict(run=d["run_id"],observations=observations,prior=prior,rules=lookup,scores=scores))
        active={json.loads(body)["capability"]:rid for rid,body in db.execute(
            "SELECT id,body FROM local_reviews WHERE scope=? AND active=1",(scope,))}
        for cap in SCOPES:
            r=lookup[cap]
            if r["decision"]!="ESCALATE":
                if cap in active:
                    item=json.loads(db.execute("SELECT body FROM local_reviews WHERE id=?",(active[cap],)).fetchone()[0])
                    if item["status"].upper()=="PENDING":
                        item.update(status="RESOLVED" if cap!=SCOPES[-1] else "EXPIRED",decided_at=stamp)
                    db.execute("UPDATE local_reviews SET active=0,body=? WHERE id=?",(json.dumps(item),active[cap]))
            elif cap not in active:
                item=dict(id=uuid.uuid4().hex,agent=r["agent"],reason=r["reason"],supporting=ids,
                          contradicting=against,capability=cap,time=stamp,status="PENDING")
                db.execute("INSERT INTO local_reviews VALUES(?,?,1,?)",(scope,item["id"],json.dumps(item)))
    queue=[dict(json.loads(body),active=bool(active)) for body,active in db.execute(
        "SELECT body,active FROM local_reviews WHERE scope=? ORDER BY active DESC,rowid DESC LIMIT 30",(scope,))]
    for item in queue:
        item["status"]=item["status"].upper()
        if not item["active"] and item["status"]=="PENDING":
            item["status"]="RESOLVED"  # legacy closed row, resolution time unknown
        if item["status"] in ("APPROVED","REJECTED"): item["decision"]=item["status"]
        item["active"]=item["status"]=="PENDING"
    history=recent("conflict")
    unavailable=sum(r["result"] in ("NOT_CHECKED","UNAVAILABLE") for r in matrix)
    summary=dict(performed=len(matrix)-unavailable,unavailable=unavailable,
        passed=sum(r["result"]=="PASSED" for r in matrix),
        degraded=sum(r["result"]=="DEGRADED" for r in matrix),
        failed=sum(r["result"] in ("FAILED","CONFLICTING") for r in matrix),
        detected=len(history),resolved=sum(r["status"]!="Unresolved" for r in history),
        pending=sum(r["status"]=="Unresolved" for r in history))
    d["control"]=dict(summary=summary,matrix=matrix,quality=quality,scores=scores,rules=rules,changes=changes,
        events=recent("permission",80),conflicts=history,reviews=queue,outlook=outlook(d,forecast))
    d["permissions"]={k:r["decision"] for k,r in lookup.items()}
    return d["permissions"]
