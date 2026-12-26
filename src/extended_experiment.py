"""Offline component replay. No operational database, HTTP client or training code."""
import csv
import json
from datetime import datetime, timedelta, timezone
from time import perf_counter_ns
from src.extended_inputs import CASES, PLAN, ROOT, stimuli, inject, expected
from src.research_control import inspect, controls, compare, CFG, config
from src.trust_score import _agent, load_config
from src.disaster_state_manager import run_statistics
from src.research_trials import baseline

TRUST=load_config()
STATE=config("disaster_state")
START=datetime(2026,1,1,tzinfo=timezone(timedelta(hours=5,minutes=30)))
LABELS=["ALLOW","BLOCK","RESTRICT","ESCALATE"]
METHODS=["state_only","state_trust","proposed"]


def snapshot(x,p,history,prior):
    now=START+timedelta(hours=x["h"])
    stamp=(now-timedelta(hours=x["age"])).isoformat()
    level=x["level"]
    valid=level is not None and 70<=level<=80 and level!=72
    primary=dict(station="UPPER_ANICUT",reference="reduced_level",unit="m",time=stamp,
                 source="PRIMARY_TEST",value=level)
    def gauge(source,delta):
        return dict(primary,source=source,value=round(level+delta/1000,5),independent=True)
    peer=gauge("SECOND_TEST",x["delta_mm"]) if valid and x["backup"] else None
    tolerance=p["tolerance_mm"]/1000
    conflict=bool(peer and compare(primary,peer,tolerance)[0]=="CONFLICTING")
    attempts=0
    outcome="NOT_NEEDED"
    if conflict:
        outcome="UNAVAILABLE"
        for attempts in range(1,p["retries"]+1):
            if attempts>=x["third_ready"]:
                third=gauge("THIRD_TEST",x["third_delta"])
                outcome="RESOLVED" if compare(primary,third,tolerance)[0]=="PASSED" else "PERSISTING"
                break
    unresolved=conflict and outcome!="RESOLVED"
    records=[]
    routes={"A":x["flow"],"B":"FREE_FLOW"}
    if x["fault"]==12 and x["h"]==x["onset"]:
        history["weather"]=[False]*12
    context=dict(validation_history=history,traffic_assessment=dict(routes=routes),
        conflicts_remaining=int(unresolved),cross_source_check=dict(
        status="CONSISTENT" if peer and not unresolved else "UNCHECKED",overlapping_timestamps=int(bool(peer))))
    agents={}
    for name,value,ok in [("river",dict(river_level_m=level,datum="reduced_level",unit="m"),valid),
                          ("weather",dict(rain=x["rain"]),x["weather"]),("traffic",routes,True)]:
        # Provider says valid even for the injected negative precipitation. Independent QC must catch it.
        validation="DEGRADED" if name=="weather" and x["fault"]==12 else "VALID" if ok else "INVALID"
        missing=(name=="river" and level is None) or (name=="weather" and not ok)
        r=dict(evidence_id=name+str(x["h"]),kind=name.upper(),source=dict(name="controlled "+name),
               evidence_class="UNAVAILABLE" if missing else "SIMULATED",location=dict(station_id="UPPER_ANICUT"),
               observed_at=stamp if name=="river" else now.isoformat(),retrieved_at=now.isoformat(),
               freshness=dict(max_age_hours=p["fresh_hours"]),value=value,validation=dict(status=validation))
        records.append(r)
        agents[name]=_agent(name,r,context,"simulated",now,TRUST)
        if missing: agents[name].update(valid=False,fresh=False,comparison="MISSING")
    if peer:
        records.append(dict(kind="RIVER_LEVEL_COMPARISON",evidence_id="second",location=dict(station_id="UPPER_ANICUT"),
                            value=dict(instrument=peer,conflicting_readings=[])))
    doc=dict(trust=dict(agents=agents,score=round(sum(a["score"]*TRUST["agent_weights"][n] for n,a in agents.items()),4)),
             evidence_layer=dict(records=records),river=dict(reverification=dict(outcome=outcome,attempts=attempts)),
             weather=dict(current=dict(values=dict(precipitation=x["rain"] if x["weather"] else None,temperature_2m=28))),
             monitoring=dict(traffic=dict(assessment=context["traffic_assessment"])),risk={},
             llm=dict(status=x["groq"],authorizes_actions=False))
    matrix,obs,events=inspect(doc,prior,True,tolerance)
    for n,a in agents.items():
        passed=a["valid"] and a["fresh"] and not any(r["result"] in ("FAILED","CONFLICTING")
            for r in matrix if r["agent"]==n)
        history[n]=(history[n]+[passed])[-12:]
    return doc,matrix,obs,bool(events),outcome,attempts


def advance(state,entries,x,hydro,roads):
    # Exogenous severity bins, followed by the project's persistence sampler.
    condition=("INSUFFICIENT" if not hydro else "EMERGENCY" if x["level"]>=75.5 else
               "ALERT" if x["level"]>=75 or x["rain"]>=30 or x["fault"]==4 else
               "IMPROVED" if x["rain"]>=4 else "NORMAL")
    at=START+timedelta(hours=x["h"]-x["age"])
    entries.append(dict(condition=condition,observed_at=at.isoformat()))
    for rule in STATE["rules"][state]:
        if condition not in rule["when"]: continue
        stat=run_statistics(entries,rule)
        if stat["observations"]<rule["min_observations"] or stat["span_hours"]<rule["min_hours"]: continue
        if state=="RECOVERY" and rule["to"]=="NORMAL" and not roads: continue
        return rule["to"],condition,(at-datetime.fromisoformat(stat["since"])).total_seconds()/3600
    return state,condition,None


def run(p,frozen=None):
    policy=dict(CFG,trust={k:max(0,v+p["trust_delta"]) for k,v in CFG["trust"].items()})
    rows=[]
    for case,name in enumerate(CASES,1):
        for seed in PLAN["seeds"]:
            history={k:[] for k in TRUST["agent_weights"]}
            state="NORMAL"
            entries=[]
            prior={}
            for raw in stimuli(case,seed):
                x=inject(raw,p)
                begin=perf_counter_ns()
                d,matrix,prior,detected,outcome,attempts=snapshot(x,p,history,prior)
                agents=d["trust"]["agents"]
                scores={n:a["score"] for n,a in agents.items()}
                eligible=all(agents[n]["fresh"] and agents[n]["valid"] and agents[n]["score"]>=60
                             and agents[n]["comparison"]!="CONFLICT" for n in ("river","weather"))
                roads=x["flow"] in ("FREE_FLOW","MODERATE")
                old=state
                state,condition,lag=advance(state,entries,x,eligible,roads)
                d["state"]=dict(persisted=dict(state=state))
                prepared=perf_counter_ns()
                # Freeze targets before invoking any authorization policy.
                target,truth=expected(x,state,scores)
                if frozen is not None: target=frozen[len(rows)]["expected"]
                start=perf_counter_ns()
                rules,_=controls(d,None,eligible,roads,True,matrix,policy)
                stop=perf_counter_ns()
                lookup={r["capability"]:r for r in rules}
                decisions={method:{cap:lookup[cap]["decision"] if method=="proposed" else
                    baseline(lookup[cap],method=="state_trust") for cap in target} for method in METHODS}
                rows.append(dict(run=f"{case:02}-{seed}",scenario=name,**x,state=state,condition=condition,
                    transition=state!=old,state_lag_h=lag,trust=scores,truth=truth,detected=detected,
                    attempts=attempts,recheck=outcome,expected=target,**decisions,
                    processing_ms=round((prepared-begin+stop-start)/1e6,5)))
    return rows


def write_csv(path,rows):
    with path.open("w",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def decisions(rows):
    for r in rows:
        for cap,target in r["expected"].items():
            yield {**{k:v for k,v in r.items() if k not in METHODS+["expected","trust"]},
                   **{n+"_trust":v for n,v in r["trust"].items()}, "capability":cap,"expected":target,
                   **{k:r[k][cap] for k in METHODS},"disagreement":r["proposed"][cap]!=target}
