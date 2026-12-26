"""Frozen-checkpoint ablation and prequential uncertainty audit. No fitting of network weights."""
import csv
import json
import hashlib
from collections import Counter
from datetime import datetime
import numpy as np
import torch

from src.lstm_validation import ROOT, SITE, H, HOURS, windows, intervals, metrics, direction, write_csv, rf
from src.gauge_inference import GaugeModel

CASES = {"A":(), "B":(0,1), "C":(0,), "D":(1,)}
METHODS = ("Fixed","Rolling","Regime","Scaled")


def mask_rain(x,channels):
    z=x.copy()
    for k in channels:
        z[:,:,[5+k,7+k]]=0
    return z


def quality(data,bounds,levels):
    a,rejected,qc=data["qc"][SITE]
    st=data["loaded"][SITE]
    raw=st["observations"]
    with (ROOT/"data/cwc/upper_anicut_hourly_2021_2025.csv").open(encoding="utf-8-sig") as f:
        ts=[datetime.fromisoformat(r["timestamp"]) for r in csv.DictReader(f) if r["station_id"]==SITE]
    assert len(ts)==st["rows_read"]
    hours={k.replace(minute=0,second=0,microsecond=0) for k in ts}
    possible=round((min(ts).replace(year=2026,month=1,day=1)-min(ts).replace(year=2021,month=1,day=1))/H)
    lines=["## Quality audit","",
        f"Upper Anicut, 2021–25 IST. {len(ts)} recorded rows. {possible} calendar hours including the edges, {possible-len(hours)} hours without a timestamp, {len(ts)-len(set(ts))} duplicate timestamps, {sum(k.minute!=0 for k in ts)} off-hour records. A :30 timestamp occupies its clock hour but never substitutes for a :00 reading.",
        f"{st['counts']['non_numeric_levels']} nonnumeric, {qc['rejected_placeholder']} fill values, {qc['rejected_out_of_range']} outside 70–80 m, {qc['rejected_spike']} sudden anomalies and {qc['rejected_stuck']} stuck readings. {len(a)} accepted. No imputation.",
        "Registry identity verified. Zero incompatible references identified in the fixed station metadata (zero gauge RL 72.6000 m). The export does not explicitly state the measurement datum. Individual reference compatibility is unknown for all rows. No datum corrections were made.",
        "", "| In-range stratum excluding 72 m fill | N | Spike | Stuck | Rejected % |","|---|---:|---:|---:|---:|"]
    for lo,hi in [(70,74.951),(74.951,80.001),(74.951,75.201),(75.201,80.001)]:
        eligible=lambda r: lo<=r["river_level_m"]<hi and r["river_level_m"]!=72
        n=sum(map(eligible,raw))
        bad=Counter(r["qc_code"] for r in rejected if eligible(r))
        lines.append(f"|[{lo}, {hi})|{n}|{bad['SPIKE']}|{sum(bad.values())-bad['SPIKE']}|{100*sum(bad.values())/n:.2f}|")
    lines += ["","High starts at training P90 (74.951 m). The final two rows subdivide the high group near the historical QC note's 75.2 m upper smooth-run level. This sensitivity check cannot distinguish genuine peaks from faults without independent measurements. High readings have a higher rejection rate, predominantly from the spike rule. Whether legitimate high observations are disproportionately removed remains undetermined. The flags are unchanged.",
        "", "Each accepted reading inside a chronological partition is a potential origin. Reject an input unless 12 adjacent accepted rows are exactly hourly inside that partition. Extra off-hour rows break continuity. The next row must be one hour after origin. For each remaining input reject the lead if any intervening hour through its target is missing, rejected or outside the partition. Rejections overlap across leads. Training counts precede the internal early-stopping split.",
        "", "| Partition | Origins | Inputs rejected | Inputs retained | Targets rejected at 1 / 3 / 6 / 12 / 24 h | Retained targets |","|---|---:|---:|---:|---|---|"]
    for part,(start,end) in bounds.items():
        group={k for k in levels if start<=k<=end}
        ordered=sorted(group)
        valid=[k for i,k in enumerate(ordered) if i>=11 and
               all(ordered[i-j]==k-j*H for j in range(12))]
        # Production research sampler requires the next row to be exactly one hour later.
        origins=[s["origin"] for s in rf.f.sample_parts(a,12,bounds)[part]]
        good=[sum(all(k+i*H in group for i in range(1,h+1)) for k in origins) for h in HOURS]
        lines.append(f"|{part}|{len(group)}|{len(group)-len(valid)}|{len(valid)}|{[len(valid)-n for n in good]}|{good}|")
    return lines


def score_methods(times,errors,scale,rising,initial,query,h):
    # Update only after a previous target has actually matured. Strictly earlier
    # than the issue hour to avoid same-hour publication assumptions.
    output={k:[] for k in METHODS}
    for i in np.flatnonzero(query):
        past=np.flatnonzero((initial|query)&(times<times[i]-h*H))
        fixed=np.flatnonzero(initial&(times<times[i]-h*H))
        local=past[rising[past]==rising[i]]
        recent=past[-80:]
        for name,index in (("Fixed",fixed),("Rolling",recent),("Regime",local if len(local)>=40 else recent),("Scaled",recent)):
            if len(index)<20:
                continue
            radius=intervals(errors[index]/scale[index])*scale[i] if name=="Scaled" else intervals(errors[index])
            e=errors[i]
            output[name].append([e<=radius,2*radius,2*radius+20*max(0,e-radius)])
    scores={}
    for name,v in output.items():
        if v:
            coverage,width,loss=np.mean(v,axis=0)
            scores[name]=(len(v),float(coverage)*100,float(width)*100,float(loss)*100)
    return scores


def run():
    torch.set_num_threads(2)
    model=GaugeModel()
    data=rf.load_analysis_inputs()
    assert data["loaded"][SITE]["identity"]["verified"]
    assert hashlib.sha256(data["raw"].read_bytes()).hexdigest()==json.loads((ROOT/"data/cwc/upper_anicut_station.json").read_text())["raw_file"]["sha256"]
    a=data["qc"][SITE][0]
    bounds=rf.f.partitions(a)
    levels=rf.f._readings(a)
    x,y,t,_,_,m,_=windows(a,levels,bounds,model.rain,12)
    base=x[:,-1,0]
    rising=x[:,-1,1]>=.0005
    scale=np.maximum(.005,x[:,-1,3])
    val,test=m["validation"],m["test"]
    cut=t[val][int(.55*sum(val))]
    result=[]
    config={"digest":model.digest,"cases":{}}
    cal=["# Forecast uncertainty audit","","The model is frozen. Errors and widths below are in centimetres. A uses historical rain, B masks both gauges. Absolute errors use the same prediction origins within each horizon. The nominal target is 90%. All results are diagnostics. Operational intervals remain unavailable.",
         "",f"Validation split at {cut.isoformat()}. Initial residuals require targets before this cut. Selection origins start 11 hours later. Select by minimum mean interval score on validation alone, requiring at least 30 scored origins. Score = width + 20 times the amount outside the interval. Freeze the selection before retrospective testing. All alternatives are shown to expose sensitivity.",
         "Fixed uses all previously completed calibration residuals with a finite-sample absolute-error rank ceil(0.9 × (n+1)). Rolling uses up to 80 latest matured errors. Regime uses preceding-hour rise versus other with at least 40 matching scores, otherwise rolling. Scaled normalizes rolling errors by trailing six-level standard deviation (floor 0.005 m) and rescales at issue. Minimum history 20 for each estimate. Test updates use earlier test targets strictly before the new forecast origin. No test labels enter method selection. Online updates are part of the predefined algorithms.",
         "Fixed quantiles would require exchangeable errors for standard conformal coverage. Serially overlapping targets, missing periods and shifting hydrology violate that assumption. Rolling methods assume locally representative errors. No formal coverage guarantee applies.",
         "", "| Case | Lead h | Method | Validation N / coverage % / width | Test N / coverage % / width | Selected |","|---|---:|---|---|---|---|"]
    shifts=[]
    for case,channels in CASES.items():
        z=((mask_rain(x,channels)-model.mean)/model.scale).clip(-10,10)
        with torch.inference_mode():
            pred=model.net(torch.tensor(z,dtype=torch.float32)).numpy().astype(float)/100
        config["cases"][case]={}
        for j,h in enumerate(HOURS):
            valid=np.isfinite(y[:,j])
            hist=val&valid
            query=test&valid
            errors=abs(pred[:,j]-y[:,j])
            floor=float(np.median(errors[hist]))
            above=hist&(abs(pred[:,j])>floor)
            correct=direction(pred[:,j])==direction(y[:,j])
            config["cases"][case][str(h)]=dict(floor_cm=100*floor,n=int(sum(hist)),
                agreement=float(np.mean(correct[hist])*100),above_n=int(sum(above)),
                above_pct=float(np.mean(correct[above])*100) if above.any() else None)
            rain_available=x[:,:,7:].any(axis=(1,2))
            for label,mask in (("All",query),("Rising",query&rising),("Rain available",query&rain_available)):
                if not mask.any(): continue
                stats=metrics(base[mask],base[mask]+y[mask,j],base[mask]+pred[mask,j],None)
                result.append(dict(case=case,hours=h,regime=label,
                    upper_hours=int(x[mask,:,7].sum()),musiri_hours=int(x[mask,:,8].sum()),
                    **{k:v for k,v in stats.items() if k in ("n","mae_m","mae_cm","rmse_m","rmse_cm","r2","direction_pct")}))
            if case not in ("A","B"):
                continue
            initial=hist&(t<cut-h*H)
            choose=hist&(t>=cut+11*H)
            scores=score_methods(t,errors,scale,rising,initial,choose,h)
            candidates=[k for k,v in scores.items() if v[0]>=30]
            selected=min(candidates,key=lambda k:scores[k][3]) if candidates else None
            final=score_methods(t,errors,scale,rising,hist,query,h)
            def show(v):
                return f"{v[0]} / {v[1]:.2f} / {v[2]:.3f}" if v else "Unavailable"
            for name in METHODS:
                cal.append(f"|{case}|{h}|{name}|{show(scores.get(name))}|{show(final.get(name))}|{'Yes' if name==selected else 'No'}|")
            if case=="A":
                radius=intervals(errors[choose])
                shifts.append(f"|{h}|{sum(choose)}|{np.mean(errors[choose])*100:.3f}|{sum(query)}|{np.mean(errors[query])*100:.3f}|{100*np.mean(errors[query]<=radius):.2f}|{200*radius:.3f}|{np.median(scale[choose])*100:.3f}|{np.median(scale[query])*100:.3f}|")
    cal+=["","## Original interval failure","",
        "The original calibration used only the late validation segment. The table compares that segment with test outcomes. Volatility is the median trailing six-hour level standard deviation with a 0.5 cm floor.",
        "", "| Lead | Calibration N | MAE | Test N | MAE | Original coverage % | Width | Calibration volatility | Test volatility |","|---|---:|---:|---:|---:|---:|---:|---:|---:|",*shifts,
        "", "The historical quantiles are too narrow for the larger test residuals. Sparse long-lead windows, serial dependence and different river variability make the effective sample smaller still. The archive cannot establish a single physical cause. The most recent forecast is never assigned a calibrated interval from these experiments."]
    (ROOT/"FORECAST_CALIBRATION.md").write_text("\n".join(cal)+"\n",encoding="utf8")
    for r in result:
        baseline=next(a for a in result if a["case"]=="A" and a["hours"]==r["hours"] and a["regime"]==r["regime"])
        r["delta_mae_cm"]=r["mae_cm"]-baseline["mae_cm"]
    write_csv("RAINFALL_ABLATION.csv",result)
    (ROOT/"config/forecast_direction.json").write_text(json.dumps(config,indent=2),encoding="utf8")
    lines=["# Frozen checkpoint runtime validation","",f"LSTM_12.pt SHA-256 {model.digest}. No retraining. Original split, QC, scaler and clipping. The 2025 test period is retrospective. A keeps available historical rainfall. B masks both sites, C masks Upper Anicut and D masks Musiri. Masking zeros both log rainfall and availability before standardization. All four arms use the same observed river inputs. Rising means preceding hourly change ≥0.5 mm. See [full metrics](RAINFALL_ABLATION.csv). Rain counts in the CSV count available feature-hours before masking, including repeated use in overlapping windows.",
        "", "| Lead | N | A MAE cm | B | C | D | B minus A cm | Rising N | Rising A | Rising B |","|---|---|---|---|---|---|---|---|---|---|"]
    for h in HOURS:
        totals=[r for r in result if r["hours"]==h and r["regime"]=="All"]
        rises=[r for r in result if r["hours"]==h and r["regime"]=="Rising"]
        lines.append(f"|{h}|{totals[0]['n']}|"+'|'.join(f"{r['mae_cm']:.4f}" for r in totals)+f"|{totals[1]['delta_mae_cm']:+.4f}|{rises[0]['n']}|{rises[0]['mae_cm']:.4f}|{rises[1]['mae_cm']:.4f}|")
    lines+=["","Maximum absolute change in all-origin MAE after masking both gauges is %.4f cm. Changes have mixed signs. The historical effect cannot establish accuracy on generated river trajectories." % max(abs(r["delta_mae_cm"]) for r in result if r["case"]=="B" and r["regime"]=="All")]
    lines+=["","## Sensitivity to sparse rain","",
        "These windows have at least one available measurement at either gauge, including recorded zero rainfall. Other windows are unchanged by both masks. The subset is small and overlapping. No conclusion about the hydrological importance of rain follows from a small overall difference.",
        "","| Lead | Origins with rain data | A MAE cm | B MAE cm | B minus A cm |","|---|---:|---:|---:|---:|"]
    for h in HOURS:
        subset=[r for r in result if r["hours"]==h and r["regime"]=="Rain available"]
        if subset:
            lines.append(f"|{h}|{subset[0]['n']}|{subset[0]['mae_cm']:.4f}|{subset[1]['mae_cm']:.4f}|{subset[1]['delta_mae_cm']:+.4f}|")
        else:
            lines.append(f"|{h}|0|—|—|—|")
    lines+=["",*quality(data,bounds,levels),"","## Interpretation","",
        "A direction is the sign of the numerical residual. The caution threshold is the median absolute error in validation for the matching rainfall scenario and horizon. Movements inside this threshold are directionally uncertain. Above it, report only historical agreement for above-threshold predictions with at least 30 examples. No confidence probability is inferred. Synthetic sensor behavior may differ from masked historical CWC data.",
        "The production forecast is derived from the input observations. It cannot corroborate them or grant emergency authority. Historical, CWC and synthetic outcomes are separate. See [uncertainty audit](FORECAST_CALIBRATION.md). Reproduce with python -m src.forecast_runtime_validation."]
    (ROOT/"FORECAST_RUNTIME_VALIDATION.md").write_text("\n".join(lines)+"\n",encoding="utf8")


if __name__=="__main__":
    run()
