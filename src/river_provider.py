"""Adapters for the existing verified NWDP and isolated synthetic sensor streams."""
from collections import Counter
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Protocol
from pathlib import Path

from src.exercise import outlook
from src.weather_level_data import IST

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT/"config/river_agent.json").read_text())
SITE = CONFIG["station"]
QC = json.loads((ROOT/"config/river_qc.json").read_text())[SITE["station_id"]]
HOUR = timedelta(hours=1)


class RiverDataProvider(Protocol):
    def observations(self, doc: dict) -> list[dict]: ...


def observation(at, level, retrieved, simulated):
    stamp = datetime.fromisoformat(at).astimezone(timezone.utc).isoformat()
    source = "SIMULATED" if simulated else "CWC"
    valid = (type(level) in (float,int) and math.isfinite(level)
             and QC["valid_min_m"] <= level <= QC["valid_max_m"]
             and level not in QC["invalid_values_m"])
    return dict(observation_id=f"{source}-UPPER_ANICUT-{stamp}",
                station_id=SITE["station_id"], station_name=SITE["provider_station_name"],
                timestamp=stamp, retrieved_at=retrieved, river_level_m=level if valid else None,
                source="Research reservoir" if simulated else "NWDP / CWC",
                source_type=source, quality_status="VALID" if valid else "INVALID",
                unit="m", latitude=SITE["latitude"], longitude=SITE["longitude"],
                measurement_reference=SITE["data_datum"])


class RealRiverProvider:
    def observations(self, doc):
        r=doc["river"]
        stamp=r["live_fetch"].get("retrieved_at")
        if not stamp:
            return []
        if r["live_fetch"].get("verification_status")!="VERIFIED" or r["station_id"]!=SITE["station_id"] or r["level"].get("datum")!=SITE["data_datum"]:
            return []
        return sorted((observation(p["time"],p["level_m"],stamp,False) for p in r["series"]["points"]),key=lambda p:p["timestamp"])


class SimulatedRiverProvider:
    def observations(self, doc):
        x=doc["exercise"]
        replay=set(x.get("replayed",[]))
        return [dict(observation(at,v,at,True),session=x.get("id"),replayed=at in replay,
                     seeded=bool(x.get("seed_until") and at<x["seed_until"]))
                for at,v in x["series"]]


def hourly(rows, now):
    # Instantaneous top-of-hour telemetry, never a mean of future samples.
    index={}
    for row in rows:
        t=datetime.fromisoformat(row["timestamp"]).astimezone(IST)
        if t>now or t.minute or t.second or t.microsecond:
            continue
        index[t]=None if t in index else row
    if not index:
        return []
    origin=max(index)
    window=[index.get(origin-i*HOUR) for i in reversed(range(12))]
    if any(not r or r["quality_status"]!="VALID" or r["station_id"]!=SITE["station_id"]
           or r["measurement_reference"]!=SITE["data_datum"] or r["unit"]!="m" for r in window):
        return []
    if len({(r["source_type"],r.get("session")) for r in window})!=1:
        return []
    if any(abs(a["river_level_m"]-b["river_level_m"])>QC["max_jump_m"] for a,b in zip(window,window[1:])):
        return []
    return window


def select_provider(live, now):
    if live and live.get("river"):
        r=live["river"]
        level=r["level"]
        if (r["is_verified_live"] and level["role"]=="CURRENT_VERIFIED" and r["freshness"]["status"]=="FRESH"
                and r["recent_quality"].get("status")=="ACCEPTABLE"
                and level.get("datum")==SITE["data_datum"]
                and r["live_fetch"].get("verification_status")=="VERIFIED"
                and not r["cross_source_check"].get("conflicts_affecting_current_evidence")):
            provider=RealRiverProvider()
            # Observation eligibility is independent of the LSTM history requirement.
            rows=provider.observations(live)
            if rows and rows[-1]["quality_status"]=="VALID":
                last=rows[-1]
                t=datetime.fromisoformat(last["timestamp"])
                if (t==datetime.fromisoformat(level["observed_at"]) and last["river_level_m"]==level["value_m"]
                        and timedelta(0)<=now-t<=HOUR*CONFIG["max_age_hours"]):
                    return provider
    return SimulatedRiverProvider()


class ForecastLedger:
    def __init__(self,db,model=None):
        self.model=model
        self.failure="Checkpoint unavailable"
        self.db=db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY,body TEXT);
            CREATE TABLE IF NOT EXISTS predictions(id TEXT PRIMARY KEY,body TEXT);
            CREATE TABLE IF NOT EXISTS outcomes(id TEXT,source TEXT,target TEXT,predicted REAL,
                actual REAL,error REAL,PRIMARY KEY(id,target));
            CREATE INDEX IF NOT EXISTS forecast_targets ON outcomes(source,target,actual);
            CREATE TABLE IF NOT EXISTS decisions(run TEXT PRIMARY KEY,source TEXT,stamp TEXT,body TEXT);
            CREATE TABLE IF NOT EXISTS samples(name TEXT,stamp TEXT,body TEXT,PRIMARY KEY(name,stamp));
        """)

    def _match(self,rows,now,source):
        # Match one unique timestamp within the original instrument stream.
        counts=Counter(r["timestamp"] for r in rows if r["source_type"]==source)
        pending={t for t, in self.db.execute(
            "SELECT DISTINCT target FROM outcomes WHERE source=? AND actual IS NULL AND target<=?",
            (source,now.astimezone(timezone.utc).isoformat()))}
        for r in rows:
            stamp=r["timestamp"]
            if (r.get("seeded") or stamp not in pending or r["source_type"]!=source or counts[stamp]!=1
                    or r.get("replayed") or r.get("quality_status")!="VALID"
                    or r.get("station_id")!=SITE["station_id"] or r.get("unit")!="m"
                    or r.get("measurement_reference")!=SITE["data_datum"]
                    or datetime.fromisoformat(stamp)>now):
                continue
            value=r["river_level_m"]
            self.db.execute("""UPDATE outcomes SET actual=?,error=predicted-?
                WHERE source=? AND target=? AND actual IS NULL AND id IN
                (SELECT p.id FROM predictions p JOIN outcomes o ON o.id=p.id
                 WHERE o.target=? AND o.source=? AND json_extract(p.body,'$.session') IS ?
                 AND json_extract(p.body,'$.evidence_class')='DERIVED_FORECAST'
                 AND julianday(json_extract(p.body,'$.updated_at')) < julianday(o.target))""",
                (value,value,source,stamp,stamp,source,r.get("session")))

    def performance(self):
        """Latest 100 settled errors per source and lead, excluding baseline forecasts."""
        groups={}
        for source,target,origin,error in self.db.execute("""
                SELECT o.source,o.target,json_extract(p.body,'$.origin'),o.error
                FROM outcomes o JOIN predictions p ON p.id=o.id
                WHERE o.error IS NOT NULL AND json_extract(p.body,'$.checkpoint')='LSTM_12.pt'
                AND json_extract(p.body,'$.evidence_class')='DERIVED_FORECAST'
                ORDER BY o.target DESC,p.rowid DESC"""):
            h=round((datetime.fromisoformat(target)-datetime.fromisoformat(origin))/HOUR)
            errors=groups.setdefault((source,h),[])
            if len(errors)<100: errors.append(error*100)
        return [dict(source=s,hours=h,n=len(e),mae_cm=sum(map(abs,e))/len(e),
                     rmse_cm=math.sqrt(sum(v*v for v in e)/len(e)),bias_cm=sum(e)/len(e))
                for (s,h),e in sorted(groups.items())]

    def roll(self,rows,now,evaluation,*,allow_inference=True):
        if not rows:
            return None
        source=rows[-1]["source_type"]
        db=self.db
        with db:
            db.executemany("INSERT OR IGNORE INTO observations VALUES(?,?)",
                           [(r["observation_id"],json.dumps(r)) for r in rows])
            # A previous outage marker may be null in this derived ledger.
            # Replayed samples are never scored as observed future outcomes.
            db.executemany("UPDATE observations SET body=? WHERE id=? AND json_extract(body,'$.quality_status')='INVALID'",
                           [(json.dumps(r),r["observation_id"]) for r in rows if r.get("replayed")])
            self._match(rows,now,source)
            if not allow_inference:
                return None
            window=hourly(rows,now)
            available=12
            if not window:
                available=0
                expected=now.astimezone(IST).replace(minute=0,second=0,microsecond=0)
                for row in reversed(rows):
                    time=datetime.fromisoformat(row["timestamp"])
                    if time>expected:
                        continue
                    if time!=expected or row["quality_status"]!="VALID" or row["source_type"]!=source:
                        break
                    available+=1
                    expected-=HOUR
                # Explicit persistence during outages. Do not impute hourly samples.
                last=rows[-1]
                if (source!="SIMULATED" or last["quality_status"]!="VALID" or
                        not timedelta(0)<=now-datetime.fromisoformat(last["timestamp"])<HOUR):
                    return None
                window=[last]
                evaluation=None
            at=datetime.fromisoformat(window[-1]["timestamp"])
            if now-at >= (HOUR if source=="SIMULATED" else HOUR*CONFIG["max_age_hours"]):
                return None
            levels=[r["river_level_m"] for r in window]
            model=self.model
            timestamps=[r["timestamp"] for r in window]
            replayed=[r["timestamp"] for r in window if r.get("replayed")]
            seeded=[r["timestamp"] for r in window if r.get("seeded") and not r.get("replayed")]
            def annotate(f):
                missing=len(replayed)+len(seeded)
                f.update(seeded=seeded,collected=len(window)-missing,reconstructed=missing,
                         input_quality="Limited history" if len(window)<12 else
                         "Low" if missing>=4 else "Reduced" if missing else "Complete")
                if missing:
                    for row in f["rows"]:
                        row["trend"]="Direction uncertain"
                return f
            fingerprint=["direct-v2",model.gauge_inputs(window) if model else None,source,window[-1].get("session"),timestamps,levels,replayed,
                         model.digest if model else None]
            key=hashlib.sha256(json.dumps(fingerprint).encode()).hexdigest()
            cached=db.execute("SELECT body FROM predictions WHERE id=?",(key,)).fetchone()
            if cached:
                return annotate(json.loads(cached[0]))
            result=None
            reason=None
            if len(window)!=12:
                reason="Missing or invalid consecutive hourly observations"
            elif model is None:
                reason=self.failure
            else:
                try:
                    result=model.predict(window)
                except (ValueError,RuntimeError,ArithmeticError) as exc:
                    reason="Inference failed validation ("+type(exc).__name__+")"
            if result is None:
                result=outlook(None,levels,at)
                result.update(model="Persistence baseline" if len(window)==1 else "Baseline - damped trend",
                              checkpoint=None,input_shape=None,raw_cm=None)
                for row in result["rows"]:
                    row["change_cm"]=round((row["level"]-levels[-1])*100,2)
                    if len(window)==1:
                        row["trend"]="Direction uncertain"
            result.setdefault("rainfall",None)
            result.update(id=key,inputs=levels,source=source,updated_at=now.isoformat(),
                          session=window[-1].get("session"),station_id=SITE["station_id"],
                          unit="m",measurement_reference=SITE["data_datum"],
                          input_ids=[v["observation_id"] for v in window],
                          evidence_class="DERIVED_FORECAST",independent=False,authorizes_actions=False,
                          timestamps=timestamps,replayed=replayed,required=12,available=min(12,available),
                          loaded=model is not None,executed=result["checkpoint"] is not None,fallback_reason=reason)
            annotate(result)
            for row in result["rows"]:
                db.execute("INSERT INTO outcomes VALUES(?,?,?,?,NULL,NULL)",(key,source,row["time"],row["level"]))
            db.execute("INSERT INTO predictions VALUES(?,?)",(key,json.dumps(result)))
            return result
