"""Publish one decision snapshot per version, keeping derivatives outside authorization."""
import hashlib
import json
import logging
from datetime import datetime
from src.river_provider import RealRiverProvider, ForecastLedger, select_provider, SimulatedRiverProvider
from src.exercise import MIN_TRUST
from src.research_control import apply_control


def verify(doc):
    """Normalize the evidence layer's QC, temporal, cross-check and conflict findings."""
    records=doc["evidence_layer"]["records"]
    views=[]
    for name,a in doc["trust"]["agents"].items():
        r=next((v for v in records if v.get("evidence_id")==a.get("evidence_id")),{})
        comparison=a.get("comparison","NOT_CHECKED")
        status=("CONFLICTING" if comparison=="CONFLICT" else "INVALID" if not a.get("valid")
                else "STALE" if not a.get("fresh") else "DEGRADED" if r.get("validation",{}).get("status")=="DEGRADED"
                else "VALID")
        other=[v["evidence_id"] for v in records if "COMPAR" in v["kind"] or "SECONDARY" in v["kind"]]
        views.append(dict(evidence_id=r.get("evidence_id") or doc["run_id"]+"-"+name,
              agent_id=name,source=r.get("source"),source_type=r.get("evidence_class"),
              observation_timestamp=r.get("observed_at"),retrieval_timestamp=r.get("retrieved_at"),
              value=r.get("value"),unit={"river":"m","weather":"weather variables","traffic":"route status"}[name],
              freshness=r.get("freshness"),quality=r.get("quality"),verification_status=status,
              confidence=a.get("score"),comparison=comparison,
              supporting_evidence=other if comparison=="CONSISTENT" else [],
              contradicting_evidence=other if comparison=="CONFLICT" else [],
              reason=" · ".join(a["reasons"]+[comparison])))
    return views


class Monitor:
    def __init__(self,jobs):
        self.jobs=jobs
        self.ledger=ForecastLedger(jobs.db)
        self.version=None
        self.doc={"error":"Initializing monitoring and checking the first sensor window"}
        self.last_real=None

    def run(self):
        while not self.jobs.stopped.is_set():
            try:
                self.publish()
            except Exception as exc:
                logging.error("Monitoring update failed (%s)",type(exc).__name__)
                self.doc={"error":"Monitoring unavailable. Retrying automatically."}
                self.version=None
            self.jobs.stopped.wait(2)

    def publish(self):
        j=self.jobs
        now=j.clock()
        live=j.live
        if live and self.last_real!=live.get("run_id"):
            real=RealRiverProvider().observations(live)
            if real:
                with j.guard:
                    self.ledger.roll(real,now,j.dashboard._analysis_eval,allow_inference=False)
            self.last_real=live["run_id"]
        provider=select_provider(live,now)
        sim=isinstance(provider,SimulatedRiverProvider)
        mode="hybrid" if sim else "real"
        if sim and (not j.health.get("Hybrid sensor") or not j.hybrid.x.get("last")):
            return
        if sim and j.hybrid.x.get("last") and (now-j.hybrid.now()).total_seconds()>j.hybrid.step+15:
            self.doc={"error":"Sensor update overdue. Sensitive decisions suspended."}
            self.version=None
            return
        version=(mode,now.replace(minute=0,second=0,microsecond=0),id(live),id(j.hybrid.doc),id(j.hybrid.review.review),str(j.health),
                 str(j.hybrid.x.get("request")),bool(j.weather_input()),id(j.traffic),now.minute if j.traffic else None)
        if version==self.version:
            return
        d=j.snapshot(mode)
        if d.get("error"):
            self.doc=d
            return
        rows=provider.observations(d)
        last=rows[-1]
        age=(now-datetime.fromisoformat(last["timestamp"])).total_seconds()
        if age<0 or (sim and age>j.hybrid.step+15):
            self.doc={"error":"Sensor update overdue. Sensitive decisions suspended."}
            return
        if j.traffic:
            from src.traffic_integration import publish_traffic
            publish_traffic(d,j.traffic,now)
        agents=d["trust"]["agents"]
        eligible=all(agents[n].get("valid") and agents[n].get("fresh") and
                     agents[n]["score"]>=MIN_TRUST for n in ("weather","river"))
        eligible=bool(eligible and j.weather_input() and d["risk"]["risk_level"]!="INDETERMINATE"
                      and last["quality_status"]=="VALID" and (not sim or d["exercise"]["eligible"]))
        state=(d["state"].get("persisted") or {}).get("state")
        traffic=agents["traffic"]
        routes=bool(j.traffic and j.traffic.get("status")=="OK" and traffic.get("fresh")
                    and traffic.get("valid") and traffic["score"]>=MIN_TRUST and
                    d["monitoring"]["traffic"]["assessment"].get("all_routes_usable"))
        if not eligible:
            d["risk"]["risk_level"]="INDETERMINATE"
            d["risk"].update(risk_level_meaning="Current evidence or trust requirement not met",requires_human_review=True)
            d["risk"].setdefault("missing_data",[]).append(dict(item="eligibility",reason="Current evidence or trust requirement not met"))
        with j.guard:
            forecast=self.ledger.roll(rows,now,j.dashboard._analysis_eval)
            d["forecast_performance"]=self.ledger.performance()
            if forecast:
                for point in forecast["rows"]:
                    point["expired"]=datetime.fromisoformat(point["time"])<=now
            if sim and d["exercise"].get("applied") not in ("Ambient",None):
                self.doc={"error":"Waiting for the next ambient sensor tick"}
                return
            permissions=apply_control(d,j.db,mode,forecast,eligible,routes)
            if sim:
                d["exercise"].update(forecast=forecast,permissions=permissions,eligible=eligible)
                if not eligible:
                    d["exercise"]["request"]=None
            verified=verify(d)
            body=dict(trust=d["trust"],risk=d["risk"],state=d["state"],permissions=permissions,
                      request=(d.get("exercise") or {}).get("request"),records=verified,
                      forecast_id=forecast and forecast["id"])
            with j.db:
                j.db.execute("INSERT OR REPLACE INTO decisions VALUES(?,?,?,?)",
                    (d["run_id"],mode,d["generated_at"],json.dumps(body)))
            history=[dict(time=t,**json.loads(b)) for t,b in j.db.execute(
                "SELECT stamp,body FROM decisions WHERE source=? ORDER BY rowid DESC LIMIT 60",(mode,))]
        d.update(observation=last,primary=forecast,verification=verified,permissions=permissions,
                 monitored=True,eligible=eligible,trust_history=[
                 dict(time=h["time"],**{k:a["score"] for k,a in h["trust"]["agents"].items()})
                 for h in reversed(history)],previous_scores={k:a["score"] for k,a in history[1]["trust"]["agents"].items()} if len(history)>1 else {})
        d["snapshot_id"]="monitor-"+hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()[:24]
        self.doc=d
        self.version=version
