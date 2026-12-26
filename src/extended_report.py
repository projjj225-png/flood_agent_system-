"""Run with python -m src.extended_report. Only the extended artefacts are written."""
import json
import hashlib
from collections import Counter
from src.extended_inputs import ROOT, CASES, PLAN
from src.extended_experiment import run, write_csv, decisions, LABELS, METHODS
from src.extended_metrics import evaluate, sensitivity, grouped


def generate():
    base=run(PLAN["nominal"])
    methods,metrics=evaluate(base)
    detail=list(decisions(base))
    errors=[r for r in detail if r["disagreement"]]
    write_csv(ROOT/"EXTENDED_RESEARCH.csv",detail)
    write_csv(ROOT/"BASELINE_COMPARISON.csv",[{**{k:v for k,v in m.items() if k not in ("intervals","matrix")},
        **{k+"_"+suffix:v[i] for k,v in m["intervals"].items() for i,suffix in enumerate(("low","high"))}} for m in methods])
    write_csv(ROOT/"CONFUSION_MATRIX.csv",[dict(method=m["method"],expected=label,**dict(zip(LABELS,row)))
        for m in methods for label,row in zip(LABELS,m["matrix"])])
    sweep=[dict(parameter="nominal",value="default",**sensitivity(base))]
    for field,values in PLAN["sweeps"].items():
        for value in values:
            scenario=run(dict(PLAN["nominal"],**{field:value}),None if field in ("failure","missing") else base)
            sweep.append(dict(parameter=field,value=value,**sensitivity(scenario)))
    write_csv(ROOT/"SENSITIVITY_ANALYSIS.csv",sweep)
    from src.research_trials import run as legacy
    rerun=legacy()
    original=json.loads((ROOT/"RESEARCH.json").read_text(encoding="utf-8-sig"))
    lifecycle=[dict(hour=r["hour"],state=r["state"],trust=r["trust"],draft=r["emergency_draft"],conflict=r["conflict"])
               for r in rerun["rows"] if r["case"]=="Disaster lifecycle"]
    trace=[dict(hour=r["h"],river=r["trust"]["river"],weather=r["trust"]["weather"],traffic=r["trust"]["traffic"],
                permission=r["proposed"]["monitoring report"],expected=r["expected"]["monitoring report"])
           for r in base if r["case"]==18 and r["seed"]==PLAN["seeds"][0]]
    files=["config/extended_policy.json","config/research_policy.json","config/disaster_state.json","config/trust_scoring.json",
           "src/extended_inputs.py","src/extended_experiment.py","src/extended_metrics.py","src/research_control.py","RESEARCH.json"]
    summary=dict(plan=PLAN,scenarios=CASES,methods=methods,metrics=metrics,labels=LABELS,
        runs=len(grouped(base)),cycles=len(base),decisions=len(detail),disagreements=len(errors),
        discrepancies=dict(Counter(r["scenario"] for r in errors)),lifecycle=lifecycle,trace=trace,sensitivity=sweep,
        hashes={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in files},
        original=dict(probes_match=rerun["probes"]==original["probes"],cycles=len(rerun["rows"]),
            scenarios=len(rerun["cases"]),counts=rerun["counts"]),
        per_case=[dict(name=name,**sensitivity([r for r in base if r["scenario"]==name])) for name in CASES])
    (ROOT/"EXTENDED_RESEARCH.json").write_text(json.dumps(dict(summary,rows=base),allow_nan=False),encoding="utf8")
    path=ROOT/"frontend/public/extended"
    path.mkdir(parents=True,exist_ok=True)
    (ROOT/"frontend/src/extended-summary.json").write_text(json.dumps(summary,allow_nan=False),encoding="utf8")
    (path/"EXTENDED_RESEARCH.csv").write_bytes((ROOT/"EXTENDED_RESEARCH.csv").read_bytes())
    return summary


if __name__=="__main__":
    result=generate()
    from src.extended_document import document
    document(result)
