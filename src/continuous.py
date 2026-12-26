"""Local scheduler. UI reads never trigger provider calls or sensor generation."""
import copy
import hashlib
import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import datetime,timezone,timedelta
from src.dashboard_service import weather_block
from src.monitoring import Monitor
from src.hybrid import Hybrid, SETTINGS, ROOT, floor_time
from src.exercise import Exercise, review_slot, MIN_TRUST
from src.review_policy import material_key
from src.weather_level_service import weather_report
from src.river_monitoring_agent import parse_timestamp


def acquire(root):
    # A transaction on a dedicated file is released by the OS even after a crash.
    root.mkdir(exist_ok=True,parents=True)
    lock=sqlite3.connect(root/"scheduler.lock.sqlite",timeout=0)
    try:
        lock.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError as exc:
        lock.close()
        raise RuntimeError("A scheduler already owns this project") from exc
    return lock


class Continuous:
    def __init__(self,dashboard,settings=SETTINGS):
        self.dashboard=dashboard
        self.settings=settings
        self.root=dashboard.service.resolve_path("outputs/hybrid")
        self.owner=acquire(self.root)
        self.guard=threading.RLock()
        self.changed=threading.Event()
        self.ready=threading.Event()
        self.stopped=threading.Event()
        self.weather=self.estimate=self.live=None
        self.last_gauge=None
        self.health={}
        self.fetch_weather=dashboard.weather_fetcher
        self.fetch_traffic=dashboard.traffic_fetcher
        self.traffic=None
        self.gauge=None
        self.metrics=json.loads((ROOT/"BACKTEST.json").read_text())
        self.started=False
        self.scheduler_start=None
        self.exercise=dashboard.exercise=Exercise(dashboard)
        self.hybrid=dashboard.hybrid=Hybrid(dashboard,settings)
        self.clock=dashboard.service.clock
        self.db=sqlite3.connect(self.root/"sources.sqlite",check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, stamp TEXT, body TEXT)")
        for name,stamp,body in self.db.execute("SELECT * FROM sources"):
            if name=="Confirmed state":
                from src.disaster_state_manager import validate_state_record
                record=json.loads(body)
                if record.get("scope")=="real" and not validate_state_record(record):
                    self.confirmed=record
            if name=="Checks":
                self.checks=json.loads(body)
            if name in ("Weather","NWDP","Weather forecast","Traffic"):
                self.health[name]=dict(success=stamp,status="Refreshing",next=None)
            if name=="Weather":
                self.weather=json.loads(body)
            if name=="Last gauge":
                self.last_gauge=json.loads(body)
        dashboard.weather_fetcher=self.weather_input
        dashboard.traffic_fetcher=lambda:self.traffic or {"status":"DATA_UNAVAILABLE"}
        dashboard.continuous=self
        dashboard.service.cached_live=self.cached_live
        from src.research_trials import Experiments
        self.experiments=Experiments()
        self.monitor=Monitor(self)
        self.live_review_key=None
        self.review_due=float("inf")
        self.previous_review=None
        self.exercise.x["running"]=False
        self.hybrid.x["mode"]="Ambient"
        self.live_changes={}
        self.previous_permissions={}

    def weather_input(self):
        source=self.weather
        if source:
            age=(self.clock()-datetime.fromisoformat(source["retrieved_at"])).total_seconds()
            if 0<=age<self.settings["weather_expiry_seconds"]:
                return source
        return None

    def cached_live(self):
        # Re-run QC and freshness at decision time, never re-date a cached sample.
        item=self.gauge
        if not item:
            return dict(status="UNAVAILABLE",error="Waiting for NWDP"),None,None
        block,path=item
        if path is None:
            return copy.deepcopy(block),None,None
        verification=block["verification"]
        if hashlib.sha256(path.read_bytes()).hexdigest()!=block["snapshot_sha256"]:
            return dict(status="UNAVAILABLE",error="Snapshot hash mismatch"),None,None
        service=self.dashboard.service
        evidence=service._agent(path,service.station["station_id"],None,service._live_metadata(),
                                copy.deepcopy(verification)).run()
        return copy.deepcopy(block),evidence,path

    def refresh(self,name):
        if name=="Weather":
            source=self.fetch_weather()
            if not source or source.get("status") not in ("OK","PARTIAL"):
                raise ValueError("Open-Meteo unavailable")
            self.weather=source
            self.exercise.actual=weather_block(source)
            self.ready.set()
            self.changed.set()
            return source
        if name=="NWDP":
            service=self.dashboard.service
            block,evidence,path=service._try_live(uuid.uuid4().hex,service.config["live"])
            self.gauge=block,path
            self.changed.set()
            if not evidence or block.get("verification_status")!="VERIFIED":
                raise ValueError("Provider unavailable or identity check failed")
            return block["verification"]
        if name=="Traffic":
            try:
                self.traffic=self.fetch_traffic()
            except Exception:
                self.traffic={"status":"DATA_UNAVAILABLE"}
            if not self.traffic or self.traffic.get("status") not in ("OK","PARTIAL"):
                self.traffic=self.traffic or {"status":"DATA_UNAVAILABLE"}
                self.save_source("Traffic failure",{"status":"UNAVAILABLE"},self.clock().isoformat())
            self.changed.set()
            if not self.traffic or self.traffic.get("status") not in ("OK","PARTIAL"):
                raise ValueError("Traffic unavailable")
            return self.traffic
        if name=="Weather forecast":
            self.estimate=weather_report()
            if self.estimate.get("method")!="WEATHER_LSTM":
                raise ValueError("Weather LSTM missing inputs")
            return self.estimate
        raise KeyError(name)

    def save_source(self,name,data,stamp):
        with self.guard,self.db:
            self.db.execute("INSERT OR IGNORE INTO samples VALUES(?,?,?)",(name,stamp,json.dumps(data)))
            self.db.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?)",(name,stamp,json.dumps(data)))

    def wait_until(self,due):
        # Windows may pause relative timeouts during sleep. Recheck wall time on resume.
        while not self.stopped.is_set():
            remaining=(due-self.clock()).total_seconds()
            if remaining<=0: return
            self.stopped.wait(min(remaining,5))

    def job(self,name,period):
        failures=0
        while not self.stopped.is_set():
            attempted=self.clock().isoformat()
            delay=period
            reason=None
            try:
                data=self.refresh(name)
                stamp=(data.get("retrieved_at") if name=="Traffic" else None) or self.clock().isoformat()
                self.save_source(name,data,stamp)
                status="OK"
                failures=0
                if name=="Weather forecast":
                    delay=min(period,3601-int(time.time())%3600)
                if name=="NWDP":
                    observed=parse_timestamp(data.get("latest_record_observed_at"))
                    now=parse_timestamp(self.clock().isoformat())
                    if observed is None or now is None:
                        raise ValueError("NWDP timestamp missing or not timezone-aware")
                    age=(now-observed).total_seconds()
                    if age < -300:
                        status="Unavailable · provider timestamp is in the future"
                        reason="Latest NWDP observation is later than the monitoring clock."
                    elif age>3600*self.dashboard.service.config["max_age_hours"]:
                        reason=(f"Latest verified station observation was {observed.isoformat()} "
                                f"({age/3600:.2f} h old; freshness limit "
                                f"{self.dashboard.service.config['max_age_hours']:.2f} h).")
                        status="Stale · no recent station sample"
            except Exception as exc:
                failures+=1
                stamp=self.health.get(name,{}).get("success")
                status={"Weather":"Unavailable · check Open-Meteo connection",
                        "Traffic":"Unavailable · check TomTom configuration or routes",
                        "NWDP":"Unavailable · provider or identity failure",
                        "Weather forecast":"Degraded · model inputs or checkpoint unavailable"}[name]
                if name=="NWDP" and self.gauge:
                    reason=(self.gauge[0].get("error") or
                            "; ".join(self.gauge[0].get("failed_checks",[])) or
                            f"{type(exc).__name__} while validating NWDP data")
                else:
                    reason=f"{type(exc).__name__} during {name} refresh"
                delay=min(period,max(300 if name=="NWDP" else 1,self.settings["retry_seconds"]*2**min(6,failures-1)))
                logging.warning("%s refresh failed (%s)",name,type(exc).__name__)
            if name=="Traffic":
                status=(self.traffic or {}).get("provider_status",status)
                delay=max(30,(self.traffic or {}).get("retry_seconds",900))
            with self.guard:
                due=self.clock()+timedelta(seconds=delay)
                self.health[name]=dict(status=status,attempt=attempted,success=stamp,
                                       next=due.isoformat(),reason=reason)
            self.wait_until(due)

    def evaluate_live(self):
        while not self.stopped.is_set():
            self.changed.wait(5)
            self.changed.clear()
            try:
                source=self.weather_input()
                now=self.clock()
                if source is None:
                    self.exercise.actual=None
                if not self.gauge:
                    continue
                expiry=getattr(self,"expiry",None)
                key=(self.gauge[0].get("retrieved_at"),id(self.traffic),
                     source.get("retrieved_at") if source else None,self.gauge[0]["status"])
                if key==getattr(self,"last_key",None) and (not expiry or now<expiry) and time.monotonic()<self.review_due:
                    continue
                doc=self.dashboard._real()
                if doc.get("error"):
                    raise ValueError("Live evaluation unavailable")
                level=doc["river"]["level"]
                if doc["river"]["live_fetch"].get("verification_status")=="VERIFIED" and level.get("value_m") is not None:
                    self.last_gauge=level
                    self.save_source("Last gauge",level,now.isoformat())
                fresh=doc["river"]["freshness"]
                self.expiry=None
                if fresh.get("status")=="FRESH" and level.get("observed_at"):
                    self.expiry=datetime.fromisoformat(level["observed_at"])+timedelta(hours=fresh["max_age_hours"])
                previous=(self.live or {}).get("trust",{}).get("score")
                score=doc["trust"].get("score")
                doc["trust"].update(previous=previous,change=round(score-previous,2) if None not in (score,previous) else None)
                for item in doc["safety"].get("decisions",[]):
                    name=item["capability"]
                    status="Pending approval" if item["allowed"] and item.get("human_approval_required") else "Allow" if item["allowed"] else "Block"
                    previous=self.previous_permissions.get(name)
                    if previous!=status:
                        self.live_changes[name]=dict(previous=previous,at=doc["generated_at"])
                        self.previous_permissions[name]=status
                doc["live_changes"]=copy.deepcopy(self.live_changes)
                self.live=doc
                self.last_key=key
            except Exception:
                logging.error("Live processing failed. Retrying in 15 seconds.")
                self.live=None
                self.stopped.wait(15)

    def run(self,workflow,audit):
        # Preserve decision binding. Never attach an older review to a new live ID.
        from src.llm_orchestrator import review_workflow,empty_result
        key=material_key(workflow,MIN_TRUST)
        if self.live_review_key==key and time.monotonic()<self.review_due:
            previous=self.previous_review or {}
            if previous.get("expires_at") and datetime.fromisoformat(previous["expires_at"])>datetime.now(timezone.utc):
                if previous.get("decision_id")==workflow["decision_id"]:
                    return dict(previous,cached=True)
                return dict(empty_result("DISABLED","No material change. Using cached report from the previous decision."),
                            previous_review=dict(previous,cached=True))
            if previous.get("next_retry_at"):
                return dict(empty_result("RATE_LIMITED",previous["reason"]),next_retry_at=previous["next_retry_at"])
            return empty_result("DISABLED","No material change. No current cached review.")
        with review_slot:
            result=review_workflow(dict(workflow,continuous_review=True),audit)
        self.live_review_key=key
        self.previous_review=result
        retry=result.get("retry_after_seconds")
        if result["status"] in ("BUSY","UNAVAILABLE") or any(
                r.get("error_code") in ("PROVIDER_TIMEOUT","PROVIDER_UNAVAILABLE") for r in result["reports"].values()):
            retry=retry or 60
        self.review_due=time.monotonic()+retry if retry else float("inf")
        return result

    def sensor(self):
        from src.gauge_inference import GaugeModel
        try:
            self.monitor.ledger.model=GaugeModel()
        except Exception as exc:
            self.monitor.ledger.failure="Gauge checkpoint or preprocessing unavailable ("+type(exc).__name__+")"
            logging.warning("%s",self.monitor.ledger.failure)
        self.ready.wait(20)
        failure=None
        while not self.stopped.is_set():
            now=self.clock()
            step=self.hybrid.step
            due=floor_time(now,step)+timedelta(seconds=step)
            try:
                weather=self.weather_input()
                with self.hybrid.lock:
                    self.hybrid.actual=weather_block(weather)
                    self.hybrid.sample(now,weather)
                x=self.hybrid.x
                status="OK" if x["eligible"] else "Restricted · check sensor and weather evidence"
                self.hybrid.error=None
                if x["series"][-1][1] is None:
                    failure="Sensor offline"
            except Exception as exc:
                logging.exception("Hybrid sensor evaluation failed")
                status="Failed"
                failure=("Evaluation" if self.hybrid.pending else "Collection")+" failed ("+type(exc).__name__+")"
                self.hybrid.error=failure+". Retrying automatically."
                due=min(due,self.clock()+timedelta(seconds=15))
            try:
                stats=self.hybrid.diagnostics()
            except sqlite3.Error as exc:
                logging.exception("Sensor diagnostics unavailable")
                stats={"success":self.health.get("Hybrid sensor",{}).get("success")}
                failure="Storage unavailable ("+type(exc).__name__+")"
            with self.guard:
                self.health["Hybrid sensor"]=dict(status=status,attempt=now.isoformat(),next=due.isoformat(),
                    restart=self.scheduler_start.isoformat() if self.scheduler_start else None,
                    uptime_seconds=int((now-self.scheduler_start).total_seconds()) if self.scheduler_start else 0,
                    failure=failure,**stats)
            self.wait_until(due+timedelta(milliseconds=50))

    def start(self):
        with self.guard:
            if self.started:
                return
            self.started=True
            self.scheduler_start=self.clock()
        self.exercise.start()
        for name,period in (("Weather","weather_seconds"),("NWDP","gauge_seconds"),
                            ("Traffic","weather_seconds"),("Weather forecast","forecast_seconds")):
            threading.Thread(target=self.job,args=(name,self.settings[period]),daemon=True).start()
        for task in (self.sensor,self.evaluate_live,self.monitor.run):
            threading.Thread(target=task,daemon=True).start()

    def snapshot(self,mode):
        if mode=="real":
            doc=copy.deepcopy(self.live)
        else:
            session=self.hybrid if mode=="hybrid" else self.exercise
            if not session.doc:
                return {"error":"Waiting for the first sensor cycle"}
            doc=session.snapshot()
        if not doc or doc.get("error"):
            return doc or {"error":"Waiting for verified provider response"}
        # A restored session has no current review until its next observation.
        # Surface an existing provider cooldown without issuing a request.
        review=(doc.get("exercise") or {}).get("review") or doc.get("llm") or {}
        if review.get("status") in ("BUSY","RATE_LIMITED") or review.get("next_retry_at"):
            from src.llm_orchestrator import get_orchestrator,empty_result
            try:
                runner=get_orchestrator()
                remaining=runner.budget.until-runner.monotonic()
                if remaining>0:
                    until=datetime.fromtimestamp(int(time.time()+remaining)+1,timezone.utc)
                    if review.get("status")=="BUSY":
                        review=doc["llm"]=empty_result("RATE_LIMITED","Shared Groq cooldown active.")
                    review["next_retry_at"]=until.isoformat()
                    review.pop("retry_after_seconds",None)
            except Exception:
                doc["llm"]=empty_result("UNAVAILABLE","Advisory scheduling unavailable.")
        with self.guard:
            doc["health"]=copy.deepcopy(self.health)
            doc["scheduler_status"]="Running" if self.started and not self.stopped.is_set() else "Stopped"
            doc["last_gauge"]=copy.deepcopy(self.last_gauge)
            doc["weather_estimate"]=copy.deepcopy(self.estimate)
            doc["validation_metrics"]=copy.deepcopy({k:self.metrics[k] for k in ("gauge","weather")})
            # Include async reviews, controls and health changes in the published version.
            digest=hashlib.sha256(json.dumps(doc,sort_keys=True,default=str).encode()).hexdigest()
            doc["snapshot_id"]=f"{mode}-{digest[:24]}"
            doc["operating_mode"]=mode
        return doc
