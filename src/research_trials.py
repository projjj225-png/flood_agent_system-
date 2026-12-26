"""Isolated deterministic inputs. Expected decisions are declared in config before execution."""
import csv
import io
import json
import tempfile
import threading
import time
from pathlib import Path
from src.exercise import Exercise,empty_result
from src.research_control import config,ROOT
from src.river_service import RiverEvidenceService
from src.dashboard_service import DashboardService


class Offline:
    def run(self,*args):
        return empty_result("DISABLED","Isolated research, no external service calls.")
    def latest(self):
        return None


class Trial(Exercise):
    def attach(self):
        super().attach()
        self.review=Offline()


def baseline(rule,trust):
    if not rule["state_ok"]: return "BLOCK"
    if trust and rule["actual"] is not None and rule["actual"]<rule["required"]: return "RESTRICT"
    return "ESCALATE" if rule["group"]=="proposal" else "ALLOW"


def run(evaluation=None):
    started=time.perf_counter()
    cases=[]
    rows=[]
    probes=[]
    with tempfile.TemporaryDirectory() as path:
        dash=DashboardService(RiverEvidenceService.from_file(),state_file=Path(path)/"state.json")
        dash._analysis_eval=evaluation
        trial=Trial.__new__(Trial)
        trial.directory=Path(path)
        trial.__init__(dash)
        try:
            for case in config("research_trials"):
                expected=set(case.get("conflicts",[]))
                first_bad=None
                previous=None
                for h in range(case["end"]+1):
                    trial.profile={}
                    begin=time.perf_counter()
                    if not h:
                        trial.reset(case["scenario"],5,False)
                    else:
                        trial.advance()
                    ms=round((time.perf_counter()-begin)*1000,3)
                    doc=trial.doc
                    control=doc["control"]
                    stamp=doc["generated_at"]
                    detected=any(c["time"]==stamp for c in control["conflicts"])
                    trust=control["scores"]["river"]["current"]
                    if previous is not None and trust<previous and first_bad is None:
                        first_bad=(h,previous)
                    recovery=None
                    if first_bad and trust>=first_bad[1] and h>first_bad[0]:
                        recovery=h-first_bad[0]
                        first_bad=None
                    changed=trial.x["transitions"] and trial.x["transitions"][-1]["time"]==stamp
                    revoked=[v["capability"] for v in control["changes"] if v["revoked"]]
                    rules={r["capability"]:r for r in control["rules"]}
                    probes_now=[]
                    for hour,cap,expect in case["probes"]:
                        if hour!=h: continue
                        r=rules[cap]
                        test=dict(case=case["case"],hour=h,capability=cap,expected=expect,passed=r["decision"]==expect,
                                  state_only=baseline(r,False),state_trust=baseline(r,True),proposed=r["decision"])
                        probes.append(test)
                        probes_now.append(test)
                    row=dict(case=case["case"],hour=h,time=stamp,state=trial.x["record"]["state"],
                        reviews=json.dumps({v["capability"]:v["status"] for v in reversed(control["reviews"])}),
                        inputs=json.dumps({r["agent"]:r["observed"] for r in control["matrix"] if r["check"]=="Numeric validity"}),
                        temperature=(doc["weather"].get("current") or {}).get("values",{}).get("temperature_2m"),
                        checks=json.dumps({r["agent"]+" "+r["check"]:r["result"] for r in control["matrix"]}),
                        scores=json.dumps({k:v["current"] for k,v in control["scores"].items()}),
                        decisions=json.dumps({k:v["decision"] for k,v in rules.items()}),
                        risk=doc["risk"]["risk_level"],trust=trust,drop=round(max(0,(previous or 0)-trust),2),
                        recovered_hours=recovery,conflict=detected,injected=h in expected,
                        attempts=doc["river"]["reverification"].get("attempts",0),
                        recheck=doc["river"]["reverification"].get("outcome"),
                        revoked=", ".join(revoked),emergency_draft=rules["emergency draft"]["decision"],
                        review=rules["Evidence review"]["decision"],route_review=rules["Route verification"]["decision"],
                        transition=bool(changed),cycle_ms=ms,probes=json.dumps(probes_now),
                        detection_ms=round((trial.profile["detection"]-begin)*1000,3) if detected else None,
                        revocation_ms=round((trial.profile["permission"]-begin)*1000,3) if revoked else None,
                        transition_ms=round((trial.profile["state"]-begin)*1000,3) if changed else None)
                    rows.append(row)
                    previous=trust
                cases.append(dict(name=case["case"],transitions=[t["state"] for t in trial.x["transitions"]],
                    conflicts=control["conflicts"],final=row))
        finally:
            trial.db.close()
    def latency(field):
        times=[r[field] for r in rows if r[field] is not None]
        return round(sum(times)/len(times),3) if times else None
    counts={}
    for key in ("state_only","state_trust","proposed"):
        correct=sum(p[key]==p["expected"] for p in probes)
        counts[key]=dict(correct=correct,incorrect=len(probes)-correct)
    attempted=[r for r in rows if r["attempts"]]
    recovered=[r["recovered_hours"] for r in rows if r["recovered_hours"] is not None]
    return dict(status="Complete",cases=cases,rows=rows,probes=probes,counts=counts,
        metrics=dict(cycles=len(rows),seconds=round(time.perf_counter()-started,3),
            conflicts=sum(r["conflict"] for r in rows),false_conflicts=sum(r["conflict"] and not r["injected"] for r in rows),
            missed=sum(r["injected"] and not r["conflict"] for r in rows),
            conflict_ms=latency("detection_ms"),revocation_ms=latency("revocation_ms"),transition_ms=latency("transition_ms"),
            success_pct=round(100*sum(r["recheck"]=="RESOLVED" for r in attempted)/len(attempted),2) if attempted else None,
            rechecks=len(attempted),resolved=sum(r["recheck"]=="RESOLVED" for r in attempted),
            max_trust_drop=max(r["drop"] for r in rows),recovery_hours=recovered,
            later_agreement=sum("closed" in c for case in cases for c in case["conflicts"])))


def export(report):
    stream=io.StringIO()
    writer=csv.DictWriter(stream,fieldnames=list(report["rows"][0]))
    writer.writeheader()
    writer.writerows(report["rows"])
    return stream.getvalue()


class Experiments:
    def __init__(self):
        self.lock=threading.Lock()
        self.report={"status":"Ready"}
    def start(self,evaluation):
        if not self.lock.acquire(False):
            return
        self.report={"status":"Running"}
        def work():
            try:
                self.report=run(evaluation)
            except Exception as exc:
                self.report={"status":"Failed","reason":type(exc).__name__}
            finally:
                self.lock.release()
        threading.Thread(target=work,daemon=True).start()


if __name__=="__main__":
    d=DashboardService(RiverEvidenceService.from_file())
    d.analysis()
    report=run(d._analysis_eval)
    (ROOT/"RESEARCH.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    (ROOT/"RESEARCH.csv").write_text(export(report),encoding="utf8")
    print(report["metrics"],report["counts"],report["cases"][-1]["transitions"])
