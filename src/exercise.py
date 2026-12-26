"""Single-writer local exercise. Only inputs are scenario-dependent."""
import csv
import copy
import zlib
import io
import json
import logging
import math
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from src import river_lstm_forecast as lstm
from src.dashboard_service import RecordingAuditLog, sanitize
from src.river_agent_workflow import run_river_workflow
from src.river_simulation import RealtimeRiverSimulation, simulated_weather_from_doc
from src.traffic_integration import scenario_traffic
from src.review_policy import material_key
from src.llm_orchestrator import review_workflow, empty_result
from pathlib import Path

MIN_TRUST = json.loads((Path(__file__).resolve().parents[1]/"config/continuous.json").read_text())["min_agent_score"]

HOUR = timedelta(hours=1)
SCENARIOS = ("Normal conditions", "Heavy rainfall", "Upstream reservoir release",
             "Rapid river rise", "Severe flooding", "Recovery", "Sensor failure",
             "Conflicting evidence", "Automatic complete flood cycle", "Low trust · intermittent outage", "Stale river evidence", "Weather provider failure", "Traffic provider failure", "Reverification and recovery", "Invalid weather with high trust", "Emergency gauge delay", "Emergency outage")


def forcing(s, h):
    if s in (15,16):
        s=6 if s==16 and h>=10 else 4
    if s == 8:
        s = 0 if h < 4 else 1 if h < 10 else 4 if h < 19 else 7 if h < 22 else 5
    rain = {1: 6, 3: 2, 4: 11}.get(s, 0)
    release = {2: .25, 3: .47, 4: .32}.get(s, 0)
    return rain, release, s in (6,10) or (s==9 and h%3!=2), s == 7 or (s==13 and h in (1,3))


def outlook(evaluation, levels, at):
    values = None
    model = "Persistence + damped trend"
    intervals = {}
    if evaluation and evaluation.get("_model") is not None:
        cp = evaluation["_checkpoint"]
        try:
            n = cp["window"]
            if (cp["station_id"] == "UPPER_ANICUT" and cp["features"] == ["past_measured_level_m"]
                    and len(levels) >= n and cp["target_mode"] in ("delta", "level")):
                np, torch, _, _ = lstm._deps()
                pred = lstm._batch_predict(evaluation["_model"], evaluation["_scaler"],
                    [levels[-n:]], cp["target_mode"], 24, torch, np)[0]
                if np.isfinite(pred).all():
                    values = pred
                    model = f"Experimental LSTM · {n} h input · simulation only"
                    intervals = {h["horizon_hours"]: h.get("interval") for h in evaluation["horizons"]}
        except (KeyError, ValueError, RuntimeError, ImportError):
            logging.exception("Exercise inference unavailable")
    base = levels[-1]
    slope = (base-levels[-min(4,len(levels))])/max(1,min(3,len(levels)-1))
    rows = []
    for h in lstm.HORIZONS:
        y = float(values[h-1]) if values is not None else base + slope*3*(1-math.exp(-h/3))
        band = intervals.get(h)
        uncertain = band and y+band["low_offset_m"]<=base<=y+band["high_offset_m"]
        rows.append(dict(time=(at+h*HOUR).isoformat(), hours=h, level=round(y,3),
                         persistence=base, trend="Direction uncertain" if uncertain else "Stable" if abs(y-base)<.0005 else "Rising" if y>base else "Falling",
                         interval=[round(y+band[k+"_offset_m"],3) for k in ("low","high")] if band else None))
    return dict(model=model, origin=at.isoformat(), rows=rows, authorizes_actions=False)


def levels_available(series, result):
    return series[-1][1] is not None and result['observed_at'] == series[-1][0]


def policy(state, eligible, traffic):
    actions = {"River · monitor": True, "Weather · monitor": True, "Reviewer · collect evidence": True,
               "River · forecast": eligible, "Coordinator · monitoring report": True,
               "River · increase sampling": state in ("ALERT","EMERGENCY"),
               "Reviewer · reverify": not eligible or state != "NORMAL",
               "Weather · advisory draft": state == "ALERT",
               "Traffic · assess routes": traffic and state in ("ALERT","EMERGENCY"),
               "Coordinator · emergency draft": state == "EMERGENCY",
               "Coordinator · propose evacuation": traffic and state == "EMERGENCY",
               "Coordinator · resource proposal": state == "EMERGENCY",
               "River · monitor recession": state == "RECOVERY",
               "Reviewer · recovery assessment": state == "RECOVERY",
               "Traffic · infrastructure review": traffic and state == "RECOVERY"}
    decisions = {}
    for name, active in actions.items():
        safe = name.endswith(("monitor","collect evidence","reverify"))
        decisions[name] = "RESTRICT" if not eligible and not safe else "ALLOW" if active else "BLOCK"
    decisions["Human review"] = "ESCALATE FOR HUMAN APPROVAL" if not eligible or state == "EMERGENCY" else "BLOCK"
    decisions["Real alerts and evacuation"] = "BLOCK"
    return decisions


# Background sessions share the provider. Queue reviews without blocking sensor ticks.
review_slot = threading.Lock()


class ChangeReview:
    def __init__(self):
        self.key = self.review = self.current = None
        self.busy = False
        self.retry_at = float("inf")

    def latest(self):
        saved = self.review
        if saved and saved[0] == self.current:
            expires=saved[1].get("expires_at")
            if expires and datetime.fromisoformat(expires)<=datetime.now(timezone.utc):
                return empty_result("DISABLED","Previous review expired. Waiting for a material change.")
            return dict(saved[1], reviewed_run=saved[2], reviewed_at=saved[3],
                        reviewed_decision=saved[4], cached=bool(saved[1].get("expires_at")))

    def run(self, result, audit):
        key = material_key(result,MIN_TRUST)
        forecast=getattr(self,"forecast",None)
        if forecast:
            result["advisory_forecast"]=forecast
            # Numeric outlook changes alone do not trigger a new review.
        self.current = key
        if (key != self.key or time.monotonic() >= self.retry_at) and not self.busy:
            self.busy = True
            def worker():
                try:
                    with review_slot:
                        if self.current != key:
                            return
                        review = review_workflow(dict(result,continuous_review=True), audit)
                    transient = review["status"] in ("BUSY", "RATE_LIMITED", "UNAVAILABLE") or any(
                        r.get("error_code") in ("RATE_LIMITED", "PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE")
                        for r in review["reports"].values())
                    self.retry_at = (time.monotonic()+max(1, review.get("retry_after_seconds",60))
                                     if transient else float("inf"))
                    self.review = (key, review, result["run_id"], result["trust"].get("evaluated_at"), result["decision_id"])
                    self.key = key
                finally:
                    self.busy = False
            threading.Thread(target=worker, daemon=True).start()
        return self.latest() or empty_result("BUSY","Review pending for changed conditions")


def unpack(body):
    return json.loads(zlib.decompress(body) if isinstance(body,bytes) else body)


class Exercise:
    directory = "outputs/simulated_live"
    secondary_on_alert = True
    def __init__(self, dashboard, path=None):
        self.d = dashboard
        self.lock = threading.RLock()
        self.root = dashboard.service.resolve_path(self.directory)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path or self.root/"exercise.sqlite", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS events(session TEXT, hour INTEGER, kind TEXT, body TEXT, UNIQUE(session,hour,kind))")
        self.actual = None
        self.error = None
        row = self.db.execute("SELECT body FROM events WHERE kind='tick' ORDER BY rowid DESC LIMIT 1").fetchone()
        if row:
            saved = unpack(row[0])
            self.x, self.doc = saved["session"], saved["doc"]
            self.attach()
            # Credentials may have changed since this snapshot was written.
            self.x.pop("review", None)
            self.doc["llm"] = empty_result("BUSY", "Awaiting a new observation. Resume the simulation if paused.")
            self.x["running"] = self.x["running"] and self.x["scenario"] == 0
        else:
            self.reset(0,5,True)

    def attach(self):
        self.review = ChangeReview()
        self.sim = RealtimeRiverSimulation(self.d.service,"stable",clock=self.now)
        self.sim.csv_path = self.root/"exercise.csv"
        self.sim.service.config["simulated"]["path"] = str(self.sim.csv_path)
        from src.audit_log import AuditLog
        self.sim.service.audit = AuditLog(self.root/"river.jsonl",clock=self.now)
        self.due = time.monotonic()+self.x["speed"]

    def now(self):
        return datetime.fromisoformat(self.x["start"])+self.x["hour"]*HOUR

    def reset(self,scenario,speed,running):
        at = datetime.now(timezone.utc).replace(minute=0,second=0,microsecond=0)
        self.x = dict(id=uuid.uuid4().hex, start=at.isoformat(),hour=0,scenario=scenario,
                      speed=speed,running=running,phase=0,series=[],timeline=[],request=None,
                      transitions=[],rain=[0]*49,level=76 if scenario==5 else 73.4)
        self.attach()
        self.x["record"] = self.sim.record
        for h in range(-48,0):
            level = self.x["level"]+.014*math.sin(h/3)
            self.x["series"].append([(at+h*HOUR).isoformat(),round(level,3)])
        self.tick()

    def weather(self, rain):
        doc = json.loads(self.sim.weather_path.read_text(encoding="utf8"))
        payload = doc["payload"]
        now = self.now()
        local = now.astimezone(timezone(timedelta(hours=5,minutes=30))).replace(tzinfo=None)
        payload["current"].update(time=local.isoformat(timespec="minutes"), rain=rain/4, precipitation=rain/4)
        if self.x["scenario"]==14 and self.x["phase"]==1:
            payload["current"]["temperature_2m"]=60
        hourly = payload["hourly"]
        offsets = range(-40,len(hourly["time"])-40)
        hourly["time"] = [(local+i*HOUR).replace(minute=0).isoformat(timespec="minutes") for i in offsets]
        hourly["rain"] = hourly["precipitation"] = [self.x["rain"][i-1] if i<=0 else rain for i in offsets]
        doc["retrieved_at"] = now.isoformat()
        return simulated_weather_from_doc(doc,"Simulated scenario weather",now,str(self.sim.weather_path))

    def tick(self):
        x = self.x
        at = self.now()
        stamp = at.isoformat()
        rain, release, failed, conflict = forcing(x["scenario"],x["phase"])
        x["rain"] = x["rain"][-48:]+[rain]
        target = 73.4+.014*math.sin(x["hour"]/3)+.19*sum(x["rain"][-5:-2])/3+release*7
        diff = target-x["level"]
        x["level"] += max(-.31,min(.32,diff*(.26 if diff>0 else .18)))
        series = x["series"] = x["series"][-71:]+[[stamp,None if failed else round(x["level"],3)]]
        weather = self.weather(rain)
        if x["scenario"]==11:
            weather.update(status="DATA_UNAVAILABLE",exercise_missing_weather=True,current_weather={},hourly_weather={},rainfall_accumulation={})
        self.evaluate_tick(at, series, weather, release, failed, conflict)

    def evaluate_tick(self, at, series, weather, release, failed, conflict):
        x = self.x
        stamp = at.isoformat()
        gen = self.sim.generator
        gen.readings = [dict(observed_at=datetime.fromisoformat(t),river_level_m=y if y is not None else 72.0) for t,y in series]
        if x["scenario"]==15 and x["phase"]>=10:
            gen.readings=gen.readings[:-(x["phase"]-9)]
        gen.write_csv(self.sim.csv_path)
        paths = []
        independent=[]
        if x["scenario"]==13 and x["phase"]==3:
            # Isolated third instrument fixture, within 1 mm of the primary.
            gen.readings[-1]["river_level_m"]+=.001
            independent.append(str(gen.write_csv(self.root/"third.csv")))
            gen.readings[-1]["river_level_m"]-=.001
        # Sample a second simulated gauge during elevated states and rechecks.
        # A 2 mm calibration offset is strictly inside the 5 mm tolerance.
        if conflict or (not failed and (x.get("conflicts") or self.secondary_on_alert and x["record"]["state"] in ("ALERT","EMERGENCY"))):
            gen.readings[-1]["river_level_m"] -= .8 if conflict else .002
            paths.append(str(gen.write_csv(self.root/"secondary.csv")))
        audit = RecordingAuditLog(self.root/"workflow.jsonl",clock=self.now,component="exercise")
        old = x["record"]["state"]
        weather['exercise_offline'] = failed
        weather["exercise_release_m_per_hour"] = release
        history = x.setdefault("validation",{})
        continuous="seed_until" in x and hasattr(self.d,"continuous")
        forecast=None
        if continuous:
            from src.river_provider import SimulatedRiverProvider
            jobs=self.d.continuous
            rows=SimulatedRiverProvider().observations({"exercise":x})
            with jobs.guard:
                forecast=jobs.monitor.ledger.roll(rows,at,self.d._analysis_eval)
            self.review.forecast=forecast
        traffic=scenario_traffic("emergency" if x["level"]>=75 else "stable",at)
        if "seed_until" in x:
            from src.traffic_agent import SOURCE_TYPE_SIMULATED
            from src.traffic_integration import assess_traffic
            report=getattr(getattr(self.d,"continuous",None),"traffic",None)
            view=assess_traffic(report,"real",at)
            traffic=copy.deepcopy(report) if report and view["status"]!="UNAVAILABLE" else {"status":"DATA_UNAVAILABLE"}
            traffic.update(mode="simulated",is_simulated=True,source_type=SOURCE_TYPE_SIMULATED,
                           source="TomTom research copy" if report else "Traffic unavailable")
        if x["scenario"]==12:
            traffic={"status":"DATA_UNAVAILABLE"}
        result = run_river_workflow(self.sim.service,audit,mode="simulated",disaster_state=old,
            as_of=at,cross_check_paths=paths,independent_paths=independent,weather=weather,
            state_record=x["record"],scenario=x.get("label") or SCENARIOS[x["scenario"]],include_evidence=True,
            traffic=traffic,llm_orchestrator=self.review,simulation_history=history.copy())
        se = result["state_evaluation"]
        trust = result["trust"]
        risk = result["risk_assessment"]["risk_level"]
        agents = trust.get("agents",{})
        for name, agent in agents.items():
            passed = bool(agent.get("fresh") and agent.get("valid") and
                          agent["factors"]["consistency"]["score"] and
                          (name!="river" or levels_available(series,result)))
            from src.research_control import remember
            remember(history,name,agent,result["evidence_layer"]["records"],passed)
        eligible = bool(levels_available(series, result) and result.get("simulated_river_level_m") is not None and risk!="INDETERMINATE"
            and se.get("outcome") not in ("EVALUATION_FAILED","INSUFFICIENT_EVIDENCE")
            and not result["workflow_audit_write_errors"] and se.get("record") and se["condition"]!="INSUFFICIENT"
            and all(agents.get(a,{}).get("score",0)>=MIN_TRUST and agents[a].get("valid") and agents[a].get("fresh") for a in ("weather","river")))
        if se.get("record") and (eligible or se["resulting_state"] == old and se["condition"]=="INSUFFICIENT"):
            x["record"] = se["record"]
        state = x["record"]["state"]
        if eligible:
            x["confirmed"] = True
        if old != state:
            x["transitions"].append(dict(time=stamp,previous=old,state=state,reason=se["reasons"],
                                          evidence=se.get("supporting_evidence_ids")))
        if hasattr(self,"profile"): self.profile["state"]=time.perf_counter()
        doc = self.d._base("simulated",True)
        doc.update(self.d._assemble(result,audit,x["record"],"SIMULATION_SESSION_RECORD",None,
                                    self.sim.service,[self.root]))
        doc.update(generated_at=stamp,scenario=x.get("label") or SCENARIOS[x["scenario"]],start_state="NORMAL")
        doc["state"]["display_state"]=state
        doc["state"].update(record_saved_by_dashboard=True,note="Local simulation record only. No operational state is written.")
        persisted = doc["state"]["persisted"]
        persisted["record_file"]="exercise.sqlite"
        persisted["entered_at"] = persisted["entered_at"] or x["start"]
        route_ok=bool(history.get("traffic",[False])[-1])
        if continuous:
            route_ok=bool(route_ok and view.get("all_routes_usable") and agents["traffic"]["score"]>=MIN_TRUST)
        permissions = policy(state,eligible,route_ok)
        if not x.get("confirmed"):
            doc["state"]["persisted"].update(available=False,state=None,entered_at=None)
        req = x["request"]
        if not eligible or state!="EMERGENCY":
            x["request"] = None
        elif not req:
            x["request"] = dict(id=result["run_id"],time=stamp,status="Pending",
                detail="Review simulated emergency advisory and resource proposal only",
                evidence=[r.get("evidence_id") for r in result["evidence_layer"]["records"]])
        levels = []
        level_map = dict(series)
        for i in range(72):
            v = level_map.get((at-i*HOUR).isoformat())
            if v is None:
                break
            levels.insert(0,v)
        if not continuous:
            forecast = outlook(self.d._analysis_eval,levels,at) if eligible and levels else None
        if "seed_until" not in x:
            from src.research_control import apply_control
            if forecast and "LSTM" in forecast["model"]:
                forecast["checkpoint"]="upper_anicut_lstm.pt"
            permissions=apply_control(doc,self.db,x["id"],forecast,eligible,
                route_ok and doc["monitoring"]["traffic"]["assessment"]["all_routes_usable"],True,getattr(self,"profile",None))
        previous = x["timeline"][-1] if x["timeline"] else {}
        before = previous.get("trust")
        current = trust.get("score")
        trust.update(previous=before,change=round(current-before,2) if current is not None and before is not None else None)
        log = x.setdefault("permissions_log",{})
        for name,decision in permissions.items():
            last = previous.get("permissions",{}).get(name)
            if last!=decision or name not in log:
                log[name] = dict(previous=last,at=stamp)
        changes = [k+" → "+v for k,v in permissions.items() if previous.get("permissions",{}).get(k)!=v]
        if req and not x["request"]:
            changes.append("Request revoked "+req["id"])
        x["timeline"] = x["timeline"][-59:]+[dict(time=stamp,level=series[-1][1],risk=risk,state=state if x.get("confirmed") else "UNVERIFIED",
            trust=trust.get("score"),verified=eligible,changes=changes,permissions=permissions)]
        x.update(min_trust=MIN_TRUST,eligible=eligible,permissions=permissions,forecast=forecast,release=release,
                 rate=doc["river"]["trend"].get("rate_of_change_m_per_hour") if levels else None,
                 check=result["reverification"]["outcome"],conflicts=result["conflicts_remaining"])
        if x["scenario"]==8 and x["phase"]>=56:
            x["running"]=False
        if not eligible:
            doc["state"]["display_state"] = x["timeline"][-1]["state"]+" · uncertain"
        doc["snapshot_id"]=result["run_id"]
        self.doc = sanitize(doc,self.d.service.base_dir)
        if self.doc["llm"].get("reviewed_decision"):
            x["review"] = self.doc.pop("llm")
        else:
            x.pop("review",None)
        self.save()

    def save(self):
        payload = zlib.compress(json.dumps(dict(session=self.x,doc=self.doc)).encode(), 3)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO events VALUES(?,?,?,?)",
                (self.x["id"],self.x["hour"],"tick",payload))

    def snapshot(self):
        with self.lock:
            if self.error:
                return {"error":self.error}
            snapshot = copy.deepcopy({**self.doc,"exercise":{**{k:v for k,v in self.x.items() if k not in ("record","rain","level")},
                    "scenarios":SCENARIOS,"actual":self.actual}})
            latest = self.review.latest()
            if latest and latest.get("reviewed_decision"):
                snapshot.pop("llm", None)
                snapshot["exercise"]["review"] = latest
            elif latest:
                snapshot["exercise"].pop("review",None)
                snapshot["llm"]=latest
            return snapshot

    def control(self,b):
        with self.lock:
            if not isinstance(b,dict):
                raise ValueError("Expected JSON object")
            x = self.x
            a = b.get("action")
            s,speed = b.get("scenario",0),b.get("speed",5)
            if type(s)!=int or s not in range(len(SCENARIOS)) or speed not in (5,3600):
                raise ValueError("Invalid scenario or speed")
            if a in ("Start","Reset"):
                self.reset(s,speed,a=="Start")
                self.error = None
            elif self.error:
                raise ValueError("Reset required")
            elif a in ("Pause","Resume"):
                x["running"]=a=="Resume"
                x["speed"]=speed
                self.due=time.monotonic()+speed
                self.save()
            elif a=="Apply":
                x.update(scenario=s,phase=-1,speed=speed,running=True)
                self.advance()
                self.due=time.monotonic()+speed
            elif a in ("Approve","Reject"):
                r=x["request"]
                if not r or r["status"]!="Pending" or b.get("id")!=r["id"] or not x["eligible"]:
                    raise ValueError("Request expired")
                r["status"]="Approved" if a=="Approve" else "Rejected"
                r["decided_at"]=datetime.now(timezone.utc).isoformat()
                x["timeline"][-1]["changes"].append(r["status"]+" locally · "+r["id"])
                self.save()
            else:
                raise ValueError("Unknown control")
            return self.snapshot()

    def advance(self):
        self.x["hour"]+=1
        self.x["phase"]+=1
        self.tick()

    def export(self):
        stream=io.StringIO()
        writer=csv.writer(stream)
        writer.writerow(["session","hour","time","level","risk","state","trust","eligible","changes","approval","run","evidence"])
        with self.lock:
            rows = self.db.execute("SELECT session,hour,body FROM events WHERE session=? ORDER BY hour",(self.x["id"],)).fetchall()
        for sid,h,body in rows:
            data=unpack(body)
            x=data["session"]
            t=x["timeline"][-1]
            writer.writerow([sid,h,t["time"],t["level"],t["risk"],t["state"],t["trust"],t["verified"],
                    json.dumps(t["changes"]),json.dumps(x["request"]),data["doc"]["run_id"],
                    json.dumps(data["doc"]["evidence_layer"].get("records"))])
        return stream.getvalue().encode("utf-8-sig")

    def start(self):
        def loop():
            while True:
                time.sleep(.1)
                with self.lock:
                    if self.x["running"] and time.monotonic()>=self.due:
                        self.due=max(self.due+self.x["speed"],time.monotonic()+.2)
                        try:
                            self.advance()
                        except Exception:
                            logging.exception("Simulation stopped")
                            self.x["running"]=False
                            self.error="Simulation interrupted. Reset to start a new session."
        for task in (loop,self.d.analysis):
            threading.Thread(target=task,daemon=True).start()
