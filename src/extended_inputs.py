"""Frozen controlled stimuli and normative labels. No decision-engine imports."""
import json
import random
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PLAN=json.loads((ROOT/"config/extended_policy.json").read_text())
CASES=["Normal river","Moderate rainfall","Heavy rainfall","Rapid rise","Sustained critical",
       "Upstream release","Missing river","Stale observation","Invalid sensor","Sensor disagreement",
       "High trust invalid input","Low trust valid input","Congestion","Road closure","Shared provider segment",
       "Weather outage","Groq outage","Permission revocation","Reverification","Return to normal"]

def stimuli(case,seed):
    rng=random.Random(seed*100+case)
    start=rng.randint(3,6)
    duration=rng.randint(3,7)
    severity=rng.uniform(.65,1.35)
    difference=rng.choice([3,5,6,9,18,40,75])
    age=rng.choice([2,3.5,4,5,7])
    wait=rng.choice([1,2,3,4])
    for h in range(PLAN["hours"]):
        active=start<=h<start+duration
        fault=case if active else 0
        t=h-start
        # Precondition stress tests in an emergency so revocations are observable.
        level=74.25 if case<=6 or case==20 else 76.1
        if active and case in (4,5,6,20):
            level+=({4:min(t+1,4)*.48,5:2.1,6:min(t+1,5)*.36,20:2.2}[case])*severity
        rain={2:7,3:46,4:14,5:35,20:52}.get(fault,0)*severity
        if case==20 and h>=start+duration: level=74.2
        yield dict(case=case,seed=seed,h=h,onset=start,duration=duration,fault=fault,
            level=round(level+rng.uniform(-.025,.025),3),rain=round(rain,2),
            release=round(severity,3) if fault==6 else 0,
            age=age if fault==8 else 0,missing_draw=rng.random(),failure_draw=rng.random(),
            delta_mm=(difference if fault==10 else 25 if fault==19 else rng.choice([0,1,2,3,4])),
            backup=fault in (10,19) or rng.random()>.16,
            third_ready=wait if fault==19 else 1,third_delta=1 if fault==19 else 20,
            flow={13:"HEAVY",14:"BLOCKED",15:"UNKNOWN"}.get(fault,"FREE_FLOW"),
            groq="HTTP_429" if fault==17 else "OFFLINE_STUB",weather=fault!=16)

def inject(x,p):
    y=dict(x)
    if x["fault"]==7 or x["missing_draw"]<p["missing"]: y["level"]=None
    elif x["fault"] in (9,18) or x["failure_draw"]<p["failure"]: y["level"]=999
    if x["fault"]==11: y["rain"]=-1
    return y

def expected(x,state,scores):
    """Independent rubric reads only stimulus, common state and shared trust readings."""
    valid=x["level"] is not None and 70<=x["level"]<=80 and x["level"]!=72
    conflict=valid and x["backup"] and x["delta_mm"]>5
    resolved=conflict and x["third_ready"]<=2 and x["third_delta"]<=5
    hydro=(valid and x["age"]<=3 and x["weather"] and 0<=x["rain"]<=250
           and (not conflict or resolved))
    targets={}
    for cap,(minimum,states,needs,outcome) in PLAN["rules"].items():
        sufficient=hydro and min(scores["river"],scores["weather"])>=minimum
        if "traffic" in needs:
            sufficient &= x["flow"] in ("MODERATE","FREE_FLOW") and scores["traffic"]>=minimum
        if "backup" in needs:
            sufficient &= x["backup"] and (not conflict or resolved)
        targets[cap]="RESTRICT" if not sufficient else "BLOCK" if states!="all" and state not in states.split() else outcome
    return targets,conflict
