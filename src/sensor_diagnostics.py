"""Read-only live history audit plus isolated, accelerated synthetic runs."""
from datetime import datetime,timedelta
import json
import sqlite3
import numpy as np
from src.hybrid import ROOT, IST, SETTINGS, baseline, evolve, HOUR
from src.hydro_analysis import load_analysis_inputs

STEP=timedelta(minutes=5)
START=datetime(2026,12,22,20,0,tzinfo=IST)
END=START+48*HOUR


def generate(seed,storm):
    x=dict(id=f"{seed:032x}",level=baseline(START),wet=0.,runoff=0.,noise=0.)
    series=[]
    for i in range(577):
        t=START+i*STEP
        # Intentionally controlled, not a weather observation.
        amount=5 if storm else 0
        totals={f"{n}h":amount*max(0,min(i/12,15)-max(i/12-n,12)) for n in (1,3,6,12,24)}
        totals["current_rate"]=amount if 144<=i<180 else 0
        series.append(evolve(x,t,totals,0,1/12))
    return np.array(series)


def describe(values):
    x=np.array(values)
    d=np.diff(x)
    def ac(v):
        return np.corrcoef(v[:-1],v[1:])[0,1] if np.std(v[:-1]) and np.std(v[1:]) else np.nan
    return np.array([np.std(x)*100,np.ptp(x)*100,np.median(abs(d))*100,
                     np.max(abs(d))*100,ac(x),ac(d),np.mean(d==0)*100])


def report():
    data=load_analysis_inputs()
    assert data["loaded"]["UPPER_ANICUT"]["identity"]["verified"]
    observations=data["qc"]["UPPER_ANICUT"][0]
    runs=[]
    for row in observations:
        t=row["observed_at"]
        if t.month not in (11,12,1):
            continue
        if not runs or t-runs[-1][-1][0]!=HOUR:
            runs.append([])
        runs[-1].append((t,row["river_level_m"]))
    samples=[r[i:i+49] for r in runs for i in range(0,len(r)-48,49)]
    with sqlite3.connect((ROOT/"outputs/hybrid/exercise.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        slots=[(datetime.fromisoformat(t).astimezone(IST),v,s) for t,v,s in db.execute(
            "SELECT time,level,source FROM readings ORDER BY time") if START<=datetime.fromisoformat(t)<=END]
    hourly=[(t,v,s) for t,v,s in slots if t.minute==0]
    assert len(slots)==577 and len(hourly)==49
    assert all(b[0]-a[0]==STEP for a,b in zip(slots,slots[1:]))
    lines=["# Upper Anicut · 48-hour sensor diagnostics","",
        "22 December 20:00 to 24 December 20:00 IST, 2026. The original trace is a read-only SQLite snapshot. Updated traces are accelerated research runs over the same timestamps. They are not two days of live collection. The LSTM was neither changed nor used by the generator.",
        "", "## Original input audit", "",
        "| Hour IST | Level m | SQLite origin |","|---|---:|---|"]
    for t,v,source in hourly[-12:]:
        lines.append(f"|{t:%H:%M}|{v:.3f}|{source}|")
    lines+=["","The 09:00–12:00 inputs came from a 65-slot gap (06:45–12:05), 15:00–18:00 from a 47-slot gap (14:30–18:20), and 19:00 from a 15-slot gap (18:30–19:40). No collection took place in those slots. Legacy records cannot distinguish shutdown, sleep and process failure. UTC storage aligns :30 UTC with the IST hour. No rounding or time-zone error explains the nine repairs.",
        "The longest constant run in the original trace comprises 176 five-minute seed values from 22 Dec 22:10 to 23 Dec 12:45. Seed initialization, slow seasonal movement and millimetre rounding can produce a plateau. Earlier generator versions are not recorded on these rows, so the precise original seed equation cannot be recovered from them.",
        "The previous noise update added 0.0015 × sin(epoch seconds / 1703) to 0.93 × the last noise. The 178.34-minute period repeated under dry forcing in both collected and reconstructed rows. It did not use random seeds. The original seed, replay and observation records remain intact.",
        "", "## Matched cadence", "",
        "All summary rows use 49 hourly points spanning 48 hours. Changes are per hour. ACF is lag-one Pearson correlation. The real reference takes all disjoint 49-point blocks within each continuous November–January run, using existing Upper Anicut CWC QC without interpolation. These are seasonal comparisons, not rain-matched pairs. The archive does not measure five-minute volatility.",
        "", "| Trace | SD cm | Range cm | Median absolute change cm/h | Max absolute change cm/h | Level ACF | Change ACF | Unchanged % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    def show(name,stats):
        lines.append("|"+name+"|"+"|".join(f"{v:.3f}" for v in stats)+"|")
    show("Legacy mixed synthetic history",describe([v for _,v,_ in hourly]))
    real=[]
    for sample in samples:
        stats=describe([v for _,v in sample])
        real.append(stats)
        show(f"CWC {sample[0][0]:%Y-%m-%d %H:%M}",stats)
    show(f"CWC median of {len(real)} blocks",np.nanmedian(real,axis=0))
    dry=generate(42,False)
    wet=generate(42,True)
    show("Dry run, seed 42",describe(dry[::12]))
    show("Controlled rain, seed 42",describe(wet[::12]))
    suite=[describe(generate(i,False)[::12]) for i in range(100)]
    show("Median of 100 dry runs",np.nanmedian(suite,axis=0))
    dec=np.array([abs(b["river_level_m"]-a["river_level_m"]) for a,b in zip(observations,observations[1:])
                  if b["observed_at"].month==12 and b["observed_at"]-a["observed_at"]==HOUR])
    effect=wet-dry
    lines+=["", f"Across {len(dec)} consecutive December pairs, median absolute change was {np.median(dec)*100:.2f} cm/h, P95 {np.quantile(dec,.95)*100:.2f} and P99 {np.quantile(dec,.99)*100:.2f}. Dry-run maximum five-minute step was {max(abs(np.diff(dry)))*100:.2f} cm.",
        f"The controlled 5 mm/h pulse at hours 12–15 reached a maximum difference of {effect.max()*100:.2f} cm above the paired dry trajectory at hour {np.argmax(effect)/12:.2f}. The final difference was {effect[-1]*100:.2f} cm. These values test lag and drainage, not forecast skill.",
        "", "## Assumptions and limits", "",
        "Seasonal equilibrium interpolates the existing monthly Upper Anicut medians. The earlier CWC study supplies the seasonal pattern. The fluctuation scale is guided by December hourly increments. This is a stochastic reservoir model, not a calibrated discharge or dam-operation model.",
        "At each five-minute tick the weighted rain rate is 45% current, 25% one-hour, 20% three-hour and 10% six-hour means. The antecedent rate averages 12- and 24-hour means. Open-Meteo timestamps and expiry are checked. Rain is provider data, not a local rain gauge. Fast and slow stores have two- and twelve-hour response times. Without fresh forcing the existing stores drain and no rainfall is recorded as observed. Initialization and replay have no retrospective weather input.",
        "The target adds 0.17 m per fast-store unit and 0.08 m per slow-store unit, capped together at 2.4 m, plus eight hours times the configured upstream release rate when that scenario is enabled. Relaxation takes four hours up and fifteen hours down. Correlated background velocity and sensor offsets follow Gaussian first-order processes. Persisted PCG64 state continues across restarts. Nominal caps are applied before millimetre rounding. The existing 72 m placeholder guard remains in effect.",
        "Configuration in config/continuous.json — "+json.dumps(SETTINGS["sensor_model"])+".",
        "All five-minute keys are UTC instants with an IST view (readings_ist). Source and actual attempt time are recorded. A gap logged in sensor_gaps is not evidence that the computer was powered on. Collection needs an active backend and awake computer. Existing rows age out of the 48-hour chart naturally.",
        "Any initialized or replayed input suppresses confident direction wording. One to three such hours reduce quality, four or more mark it low. This is a descriptive provenance rule, not a statistical probability. The model, preprocessing, raw outputs and authorization policy are untouched.",
        "Reproduce with python -m src.sensor_diagnostics. The report reads the preserved original period, and runs controlled seeds 0–99. No synthetic data enters the historical validation scores."]
    (ROOT/"SENSOR_BEHAVIOUR_48H.md").write_text("\n".join(lines)+"\n",encoding="utf8")


if __name__=="__main__":
    report()
