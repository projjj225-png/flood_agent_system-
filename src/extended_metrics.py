"""Metrics for paired, scenario-stratified whole-run resampling."""
import numpy as np
from collections import defaultdict
from src.extended_experiment import LABELS,METHODS
from src.extended_inputs import PLAN,CASES

def ratio(a,b):
    return np.divide(a,b,out=np.full(np.shape(a),np.nan),where=np.asarray(b)>0)

def metrics(m):
    tp=m.diagonal(axis1=-2,axis2=-1)
    actual=m.sum(-1)
    pred=m.sum(-2)
    precision=ratio(tp,pred)
    recall=ratio(tp,actual)
    return {"accuracy":ratio(tp.sum(-1),actual.sum(-1)),
        "macro_precision":np.nan_to_num(precision).mean(-1),
        "macro_recall":np.nan_to_num(recall).mean(-1),
        "macro_f1":np.nan_to_num(ratio(2*tp,actual+pred)).mean(-1),
        "false_authorization":ratio(m[...,1:,0].sum(-1),actual[...,1:].sum(-1)),
        "false_restriction":ratio(m[...,0,1:].sum(-1),actual[...,0])}

def interval(values):
    v=np.asarray(values)
    v=v[np.isfinite(v)]
    return [float(n) for n in np.percentile(v,[2.5,97.5])] if len(v) else [None,None]

def grouped(rows):
    groups=defaultdict(list)
    for r in rows: groups[r["run"]].append(r)
    return list(groups.values())

def matrices(runs):
    totals=np.zeros((len(runs),len(METHODS),4,4),dtype=int)
    pos={v:i for i,v in enumerate(LABELS)}
    for i,run in enumerate(runs):
        for r in run:
            for cap,label in r["expected"].items():
                for j,k in enumerate(METHODS):
                    totals[i,j,pos[label],pos[r[k][cap]]]+=1
    return totals

def series(run):
    out=defaultdict(list)
    for r in run:
        out["processing_ms"].append(r["processing_ms"])
        if r["transition"]: out["transition_h"].append(r["state_lag_h"])
        if r["truth"]: out["conflict_recall"].append(int(r["detected"]))
        if r["detected"]: out["conflict_precision"].append(int(r["truth"]))
        if r["attempts"]: out["recheck_success"].append(int(r["recheck"]=="RESOLVED"))
    # One event per contiguous positive episode. Latency censored at next target change.
    i=0
    while i<len(run):
        if not run[i]["truth"]:
            i+=1
            continue
        end=i+1
        while end<len(run) and run[end]["truth"]: end+=1
        out["episode_recall"].append(int(any(r["detected"] for r in run[i:end])))
        i=end
    for i in range(1,len(run)):
        for cap,target in run[i]["expected"].items():
            before=run[i-1]["expected"][cap]
            if {target,before}!={"ALLOW","RESTRICT"}: continue
            kind="revocation" if target=="RESTRICT" else "restoration"
            if run[i-1]["proposed"][cap]!=before: continue
            out[kind+"_eligible"].append(1)
            for j in range(i,len(run)):
                if run[j]["expected"][cap]!=target: break
                if run[j]["proposed"][cap]==target:
                    out[kind+"_h"].append(j-i)
                    break
        for source in ("river","weather","traffic"):
            base=run[i-1]["trust"][source]
            drop=base-run[i]["trust"][source]
            if drop<=0: continue
            out["trust_drop"].append(drop)
            for j in range(i+1,len(run)):
                if run[j]["trust"][source]>=base:
                    out["trust_recovery_h"].append(j-i)
                    break
    return out

def evaluate(rows):
    runs=grouped(rows)
    m=matrices(runs)
    n=len(PLAN["seeds"])
    rng=np.random.default_rng(PLAN["bootstrap_seed"])
    idx=(rng.integers(n,size=(PLAN["bootstrap"],len(CASES),n))+
         np.arange(len(CASES))[None,:,None]*n).reshape(PLAN["bootstrap"],-1)
    boot=metrics(m[idx].sum(1))
    total=m.sum(0)
    actual=metrics(total)
    methods=[]
    for j,key in enumerate(METHODS):
        mat=total[j]
        methods.append(dict(method=key,n=int(mat.sum()),correct=int(mat.trace()),
            false_allows=int(mat[1:,0].sum()),non_allow_n=int(mat[1:].sum()),
            false_denials=int(mat[0,1:].sum()),allow_n=int(mat[0].sum()),
            **{k:float(v[j]) for k,v in actual.items()},
            intervals={k:interval(v[:,j]) for k,v in boot.items()},matrix=mat.tolist()))
    series_by_run=[series(run) for run in runs]
    results={}
    for key in sorted(set().union(*series_by_run)):
        sums=np.array([sum(r[key]) for r in series_by_run])
        counts=np.array([len(r[key]) for r in series_by_run])
        results[key]=dict(mean=float(sums.sum()/counts.sum()),n=int(counts.sum()),total=float(sums.sum()),
                          clusters=int((counts>0).sum()),ci=interval(ratio(sums[idx].sum(1),counts[idx].sum(1))))
    results["processing_ms"]["p95"]=float(np.percentile([r["processing_ms"] for r in rows],95))
    return methods,results

def sensitivity(rows):
    m=matrices(grouped(rows)).sum(0)
    scores=metrics(m)
    return dict(**{k:float(scores["accuracy"][j]) for j,k in enumerate(METHODS)},
                macro_f1=float(scores["macro_f1"][2]),false_authorization=float(scores["false_authorization"][2]),
                false_restriction=float(scores["false_restriction"][2]),
                conflict_tp=sum(r["truth"] and r["detected"] for r in rows),
                conflict_fp=sum(not r["truth"] and r["detected"] for r in rows),
                conflict_fn=sum(r["truth"] and not r["detected"] for r in rows),
                resolved=sum(r["recheck"]=="RESOLVED" for r in rows),
                attempted=sum(r["attempts"]>0 for r in rows),decisions=int(m[0].sum()))
