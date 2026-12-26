"""Real-clock synthetic gauge. All decision inputs stay in the simulated scope."""
import copy
import json
import math
import logging
import numpy as np
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.exercise import Exercise, HOUR, unpack
from src.weather_agent import calculate_rainfall_accumulation
from src.weather_level_data import IST
from src.risk_assessment import WEATHER_SIMULATED_SOURCE_TYPE

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = json.loads((ROOT/"config/continuous.json").read_text())
MONTHS = json.loads((ROOT/"BACKTEST.json").read_text())["seasonal_medians"]
MODES = ("Ambient","Heavy rainfall","Upstream release","Sensor failure","Conflicting gauge")


def floor_time(now,seconds):
    return datetime.fromtimestamp(int(now.timestamp())//seconds*seconds,timezone.utc)


def baseline(at):
    day = at.astimezone(IST)
    first = day.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    end = (first+timedelta(days=32)).replace(day=1)
    weight = (day-first)/(end-first)
    return MONTHS[str(day.month)]*(1-weight)+MONTHS[str(end.month)]*weight


def forcing_inputs(source,at,mode,settings):
    # A separately scoped copy preserves provider timestamps and original weather.
    weather = copy.deepcopy(source or {})
    weather.update(source_type=WEATHER_SIMULATED_SOURCE_TYPE,
                   source="Hybrid research copy of Open-Meteo",source_url=None)
    retrieved = datetime.fromisoformat(weather["retrieved_at"]) if weather.get("retrieved_at") else None
    valid = (retrieved is not None and weather.get("status") in ("OK","PARTIAL")
             and -settings["sensor_seconds"] <= (at-retrieved).total_seconds() < settings["weather_expiry_seconds"])
    if valid and mode=="Heavy rainfall":
        weather["source"]="Hybrid research · synthetic rainfall override"
        rate = settings["rain_override_mm_per_hour"]
        current = weather["current_weather"]
        for key in ("rain","precipitation"):
            current["values"][key] = rate*(current.get("interval_seconds") or 900)/3600
            hourly=weather["hourly_weather"]
            hourly["variables"][key]=[rate if datetime.fromisoformat(t)>retrieved else v
                                      for t,v in zip(hourly["time"],hourly["variables"][key])]
    if valid:
        rain = calculate_rainfall_accumulation(weather["hourly_weather"],retrieved,
                                               (1,3,6,12,24),unit="mm")
        weather["rainfall_accumulation"]=rain
        totals = {k:v["precipitation"]["total"] for k,v in rain["windows"].items()}
        current = weather["current_weather"]
        amount = current["values"].get("precipitation")
        if amount is not None and all(totals.get(f"{n}h") is not None for n in (1,3,6,12,24)):
            totals["current_rate"]=amount*3600/(current.get("interval_seconds") or 900)
            return weather,totals
    weather.update(status="DATA_UNAVAILABLE",rainfall_accumulation={},current_weather={},hourly_weather={})
    return weather,None


def evolve(x,at,totals,release,dt,settings=SETTINGS):
    """Five-minute reservoir step. State, including the random stream, is persisted."""
    params=settings["sensor_model"]
    if totals:
        rate = .45*totals["current_rate"] + .25*totals["1h"] + .2*totals["3h"]/3 + .1*totals["6h"]/6
        antecedent = .5*totals["12h"]/12 + .5*totals["24h"]/24
        x["wet"] += (antecedent-x["wet"])*(1-math.exp(-dt/12))
        x["runoff"] += (rate-x["runoff"])*(1-math.exp(-dt/2))
    else:
        # Existing stores drain without claiming that rainfall was measured.
        x["wet"]*=math.exp(-dt/12)
        x["runoff"]*=math.exp(-dt/2)
    rng=np.random.default_rng(0 if "rng" in x else settings.get("initial_seed",int(x["id"],16)))
    if "rng" in x:
        rng.bit_generator.state=x["rng"]
    def correlated(previous,sd,memory):
        a=math.exp(-dt/memory)
        return a*previous+sd*math.sqrt(1-a*a)*float(rng.standard_normal())
    velocity=correlated(x.get("velocity",0.),params["velocity_sd_m_per_hour"],params["velocity_memory_hours"])
    noise=correlated(x["noise"],params["sensor_sd_m"],params["sensor_memory_hours"])
    x["rng"]=rng.bit_generator.state
    x["velocity"]=velocity
    previous=x["level"]+x["noise"]
    target=baseline(at)+min(2.4,.17*x["runoff"]+.08*x["wet"])+release*8
    delta=target-x["level"]
    hours=params["rise_hours"] if delta>0 else params["recession_hours"]
    change=delta*(1-math.exp(-dt/hours))+velocity*dt+noise-x["noise"]
    change=max(-params["max_fall_m_per_hour"]*dt,min(params["max_rise_m_per_hour"]*dt,change))
    x["noise"]=noise
    x["level"]=previous+change-noise
    value=round(previous+change,3)
    return 72.001 if value==72 else value


class Hybrid(Exercise):
    directory="outputs/hybrid"
    secondary_on_alert=False

    def __init__(self,dashboard,settings=SETTINGS,path=None):
        self.settings=settings
        self.step=settings["sensor_seconds"]
        if self.step<=0 or 3600%self.step:
            raise ValueError("Sensor period must divide an hour")
        self.pending=False
        super().__init__(dashboard,path)
        self.db.execute("CREATE TABLE IF NOT EXISTS sensor_checkpoint(singleton INTEGER PRIMARY KEY CHECK(singleton=1),body TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS sensor_gaps(first TEXT PRIMARY KEY,last TEXT,slots INTEGER,detected TEXT)")
        checkpoint=self.db.execute("SELECT body FROM sensor_checkpoint WHERE singleton=1").fetchone()
        if checkpoint:
            saved=json.loads(checkpoint[0])
            if not self.x.get("last") or saved["last"]>self.x["last"]:
                self.x=saved
                self.pending=True
                self.attach()
        self.x["running"]=True
        self.x.pop("replayed",None)
        self.db.execute("CREATE TABLE IF NOT EXISTS readings(time TEXT PRIMARY KEY, level REAL, source TEXT, forcing TEXT)")
        self.db.execute("CREATE VIEW IF NOT EXISTS readings_ist AS SELECT datetime(time,'+330 minutes') AS time_ist,level,source,forcing FROM readings")

    def reset(self,*args):
        at=floor_time(self.d.service.clock(),self.step)
        start=at-48*HOUR
        x=self.x=dict(id=uuid.uuid4().hex,start=at.isoformat(),hour=-1,phase=0,scenario=0,
                    label="Hybrid research",speed=self.step,running=True,mode="Ambient",
                    series=[],timeline=[],transitions=[],request=None,level=baseline(start),
                    noise=0.,wet=0.,runoff=0.,last=None,seed_until=at.isoformat())
        self.attach()
        x["record"]=self.sim.record
        # Consistent synthetic dry-start history, never represented as archived weather.
        for i in range(48*3600//self.step):
            stamp=start+timedelta(seconds=i*self.step)
            x["series"].append([stamp.isoformat(),evolve(x,stamp,None,0,self.step/3600,self.settings)])
        self.doc={}

    def now(self):
        return datetime.fromisoformat(self.x["last"] or self.x["start"])

    def restore_history(self,end):
        """Replay only absent clock slots. Stored sensor failures remain null."""
        x=self.x
        step=timedelta(seconds=self.step)
        start=end-48*HOUR
        if not x["last"]:
            if start!=datetime.fromisoformat(x["series"][0][0]):
                x.update(level=baseline(start),wet=0.,runoff=0.,noise=0.,velocity=0.,seed_until=end.isoformat())
                x.pop("rng",None)
                x["series"]=[[(start+i*step).isoformat(),evolve(x,start+i*step,None,0,self.step/3600,self.settings)]
                             for i in range(48*3600//self.step)]
            return
        last=self.now()
        missed=int((end-last)/step)-1
        if missed>0:
            logging.warning("Synthetic collection gap: %d slots after %s",missed,last.astimezone(IST))
            self.db.execute("INSERT OR IGNORE INTO sensor_gaps VALUES(?,?,?,?)",
                ((last+step).isoformat(),(end-step).isoformat(),missed,end.isoformat()))
            # Advance the persisted stores even across outages longer than the graph.
            cursor=last+step
            while cursor<start:
                evolve(x,cursor,None,0,self.step/3600,self.settings)
                cursor+=step
        stop=min(end-step,last) if end>last else last
        stored={datetime.fromisoformat(t):(v,kind) for t,v,kind in self.db.execute(
            "SELECT time,level,source FROM readings WHERE time BETWEEN ? AND ?",
            (start.isoformat(),stop.isoformat()))}
        series=[]
        repairs=[]
        state=None
        for i in range(48*3600//self.step+int(end==last)):
            at=start+i*step
            stamp=at.isoformat()
            if at in stored:
                value,kind=stored[at]
                if kind not in ("SIMULATED_SEED","SIMULATED_SENSOR","SIMULATED_REPLAY"):
                    raise ValueError("Unexpected source in simulation history")
                state=None
            else:
                if at>last:
                    state=x
                elif state is None:
                    # Find the exact previous reservoir state, including lag and noise.
                    prev=(at-step).isoformat()
                    state=dict(id=x["id"],level=baseline(at),wet=0.,runoff=0.,noise=0.)
                    if series and series[-1][1] is not None:
                        state["level"]=series[-1][1]
                    for (body,) in self.db.execute("SELECT body FROM events WHERE session=? AND kind='tick' ORDER BY hour DESC",(x["id"],)):
                        saved=unpack(body)["session"]
                        if saved["last"]==prev:
                            state=saved
                            break
                        if saved["last"]<prev:
                            break
                value=evolve(state,at,None,0,self.step/3600,self.settings)
                if at<=last:
                    # A missing ledger row may still exist in the persisted snapshot.
                    value=dict(x["series"]).get(stamp,value)
                repairs.append((stamp,value,json.dumps({"session":x["id"],"rain":None,"replayed_at":end.isoformat()})))
            series.append([stamp,value])
        if repairs:
            self.db.executemany("INSERT INTO readings VALUES(?,?,'SIMULATED_REPLAY',?)",repairs)
        x["series"]=series
        x["replayed"]=[t for t,v,k in self.db.execute(
            "SELECT time,level,source FROM readings WHERE time>=? AND source='SIMULATED_REPLAY'",(start.isoformat(),))]

    def sample(self,now,source):
        with self.lock:
            at=floor_time(now,self.step)
            x=self.x
            if x["last"] and at<self.now():
                return False
            prior=copy.deepcopy(x)
            new=not x["last"] or at>self.now()
            mode=x["mode"] if new else x["applied"]
            release=self.settings["release_m_per_hour"] if mode=="Upstream release" else 0
            failed=mode=="Sensor failure"
            try:
                with self.db:
                    if not x["last"] or at-self.now()>timedelta(seconds=self.step) or "replayed" not in x:
                        self.restore_history(at)
                    if not new and not self.pending:
                        return False
                    weather,totals=forcing_inputs(source,at,mode,self.settings)
                    if new:
                        if not x["last"]:
                            self.db.executemany("INSERT OR IGNORE INTO readings VALUES(?,?,'SIMULATED_SEED',NULL)",x["series"])
                        value=evolve(x,at,totals,release,self.step/3600,self.settings)
                        x["series"].append([at.isoformat(),None if failed else value])
                        x["series"]=x["series"][-(48*3600//self.step+1):]
                        x["replayed"]=[t for t in x.get("replayed",[]) if t>=x["series"][0][0]]
                        x.update(last=at.isoformat(),hour=x["hour"]+1,forcing=totals,
                                 applied=mode,previous_level=x["series"][-2][1])
                        self.db.execute("INSERT INTO readings VALUES(?,?,'SIMULATED_SENSOR',?)",
                            (*x["series"][-1],json.dumps(dict(mode=mode,rain=totals,
                                release=release,attempt=now.astimezone(IST).isoformat(),version=2))))
                        self.db.execute("INSERT OR REPLACE INTO sensor_checkpoint VALUES(1,?)",(json.dumps(x),))
            except Exception:
                self.x=prior
                raise
            # The reading survives a downstream model, evaluation or audit failure.
            self.pending=True
            committed=copy.deepcopy(x)
            previous_doc=self.doc
            try:
                weather["exercise_missing_weather"]=totals is None
                self.evaluate_tick(at,x["series"],weather,release,failed,mode=="Conflicting gauge")
            except Exception:
                self.x,self.doc=committed,previous_doc
                raise
            self.pending=False
            return new

    def diagnostics(self):
        with self.lock:
            x=self.x
            counts={kind:n for kind,n in self.db.execute(
                "SELECT source,count(*) FROM readings WHERE time>=? AND time<=? AND level IS NOT NULL GROUP BY source",
                (x["series"][0][0],x["series"][-1][0]))}
            last=self.db.execute("SELECT max(time) FROM readings WHERE source='SIMULATED_SENSOR' AND level IS NOT NULL").fetchone()[0]
            gap=self.db.execute("SELECT first,last,slots FROM sensor_gaps ORDER BY first DESC LIMIT 1").fetchone()
            return dict(success=last,missing=max(0,48*3600//self.step+1-sum(counts.values())),
                reconstructed=counts.get("SIMULATED_REPLAY",0),initialized=counts.get("SIMULATED_SEED",0),
                collected=counts.get("SIMULATED_SENSOR",0),last_gap=gap,
                model_since=self.db.execute("SELECT min(time) FROM readings WHERE source='SIMULATED_SENSOR' AND json_extract(forcing,'$.version')=2").fetchone()[0])

    def control(self,b):
        with self.lock:
            if isinstance(b,dict) and b.get("action")=="Force":
                if b.get("mode") not in MODES:
                    raise ValueError("Unknown forcing")
                self.x["mode"]=b["mode"]
                self.save()
                return self.snapshot()
            if not isinstance(b,dict) or b.get("action") not in ("Approve","Reject"):
                raise ValueError("The real clock cannot be changed")
            return super().control(b)

    def snapshot(self):
        doc=super().snapshot()
        doc["exercise"].pop("rng",None)
        doc["hybrid"]=True
        doc["exercise"]["scenarios"]=MODES
        doc["exercise"]["sensor_ist"]=self.now().astimezone(IST).isoformat()
        return doc
