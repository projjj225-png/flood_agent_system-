"""Provider-wide scheduling for the shared dashboard orchestrator."""
import json
import time
import math
import random
from collections import deque
from datetime import datetime, timezone, timedelta


def material_key(result,threshold):
    records=result.get("evidence_layer",{}).get("records",[])
    river=next((r.get("value") or {} for r in records if r.get("kind")=="RIVER_LEVEL"),{})
    traffic=result.get("traffic_assessment") or {}
    trust=result["trust"]
    return (result["risk_assessment"]["risk_level"],result["state_evaluation"]["resulting_state"],
            result.get("disaster_state"),trust.get("band"),str(result["conflicts_remaining"]),
            result["evidence_freshness"],result.get("evidence_quality"),river.get("trend_direction"),
            traffic.get("status"),tuple(sorted(traffic.get("routes",{}).items())),
            tuple(sorted((k,v.get("band"),v.get("valid"),v.get("fresh"),(v.get("score") or 0)>=threshold)
                         for k,v in trust.get("agents",{}).items())))


def deadline(seconds):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()


class RequestBudget:
    # Calls are serialized by Orchestrator.run, including all dashboard modes.
    def __init__(self,config,clock):
        self.clock=clock
        self.calls=deque()
        self.limits=[(60,config.get("requests_per_minute",8)),(86400,config.get("requests_per_day",500))]
        self.failures=0
        self.until=0

    path=None

    def restore(self,path):
        """Persist scheduling metadata only, never reports or credentials."""
        self.path=path
        if path.exists():
            state=json.loads(path.read_text(encoding="utf8"))
            offset=self.clock()-time.time()
            self.until=state["until"]+offset
            self.calls=deque(t+offset for t in state["calls"])
            self.failures=state["failures"]

    def save(self):
        if self.path:
            self.path.parent.mkdir(exist_ok=True,parents=True)
            tmp=self.path.with_suffix(".pending")
            offset=time.time()-self.clock()
            tmp.write_text(json.dumps(dict(calls=[t+offset for t in self.calls],
                until=self.until+offset,failures=self.failures)),encoding="utf8")
            tmp.replace(self.path)

    def reserve(self):
        now=self.clock()
        while self.calls and self.calls[0]<=now-86400:
            self.calls.popleft()
        for period,n in self.limits:
            if len(self.calls)>=n:
                self.until=max(self.until,self.calls[-n]+period)
        if now<self.until:
            return math.ceil(self.until-now)
        self.calls.append(now)
        self.save()
        return 0

    def throttle(self,seconds):
        self.failures=min(10,self.failures+1)
        base=min(3600,60*2**(self.failures-1))
        delay=math.ceil(max(seconds,base)+random.uniform(0,base/5))
        self.until=max(self.until,self.clock()+delay)
        self.save()
        return delay
