"""Separate research run. Never writes operational artifacts or reads 2026 telemetry."""
import json
from datetime import datetime, timedelta
import numpy as np
import torch
from torch import nn
from sklearn.linear_model import Ridge
from src import river_lstm_forecast as f
from src.river_multivariate import rain
from src.hydro_analysis import load_analysis_inputs

OUT = f.MODEL_DIR / "rolling_final"
H = f.HORIZONS
hour = timedelta(hours=1)


class Direct(nn.Module):
    def __init__(self, kind):
        super().__init__()
        self.cell = getattr(nn, kind)(9, 12, batch_first=True)
        self.head = nn.Sequential(nn.Dropout(.15), nn.Linear(12,5))

    def forward(self, x):
        return self.head(self.cell(x)[0][:,-1])


def features(level, gauges):
    # All rolling features restart inside each lookback.
    d = np.diff(level,prepend=level[0])
    rows = []
    for i,v in enumerate(level):
        recent = level[max(0,i-5):i+1]
        rows.append([v,d[i],v-recent.mean(),recent.std(),v-level[0],
                     *[np.log1p(g[i]) if g[i] is not None else 0 for g in gauges],
                     *[float(g[i] is not None) for g in gauges]])
    return rows


def arrays(samples, levels, rain_maps):
    xs,ys,ends = [],[],[]
    for s in samples:
        t = s["origin"]
        ts = [s["start"]+i*hour for i in range(len(s["window"]))]
        xs.append(features(np.array(s["window"]),[[g.get(k) for k in ts] for g in rain_maps]))
        ys.append([levels[t+h*hour]-levels[t] if all(t+i*hour in levels for i in range(1,h+1))
                   else np.nan for h in H])
        ends.append(t)
    return np.array(xs),np.array(ys),np.array(ends)


def targets(y, times, end):
    return np.where(np.array([[t+h*hour<=end for h in H] for t in times]),y,np.nan)


def fit(kind,x,y,train,stop,query,path=None):
    mean=x[train].mean((0,1))
    scale=x[train].std((0,1)).clip(.001)
    z=((x-mean)/scale).clip(-10,10)
    if kind=="Ridge":
        flat=z.reshape(len(x),-1)
        pred=np.zeros((query.sum(),5))
        coefs=[]
        for j in range(5):
            mask=train & np.isfinite(y[:,j])
            reg=Ridge(alpha=100).fit(flat[mask],y[mask,j])
            pred[:,j]=reg.predict(flat[query])
            coefs.append([reg.coef_.tolist(),reg.intercept_])
        if path:
            f._save_json(path.with_suffix(".json"),dict(mean=mean.tolist(),scale=scale.tolist(),coefficients=coefs))
        return pred,[]
    torch.manual_seed(42)
    model=Direct(kind)
    opt=torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=.01)
    x1=torch.tensor(z,dtype=torch.float32)
    y1=torch.tensor(y*100,dtype=torch.float32)
    def loss(idx):
        p=model(x1[idx])
        a=y1[idx]
        m=a.isfinite()
        return nn.functional.smooth_l1_loss(p[m],a[m])
    best=float("inf")
    history=[]
    for epoch in range(24):
        model.train()
        total=0
        for batch in np.array_split(np.where(train)[0],int(train.sum()//128)+1):
            opt.zero_grad()
            value=loss(batch)
            value.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1)
            opt.step()
            total+=value.item()*len(batch)
        model.eval()
        with torch.no_grad():
            val=loss(stop).item()
        history.append([total/int(train.sum()),val])
        if val<best:
            best,at=val,epoch
            weights={k:v.clone() for k,v in model.state_dict().items()}
        elif epoch-at>=4:
            break
    model.load_state_dict(weights)
    if path:
        torch.save(dict(state_dict=weights,mean=mean.tolist(),scale=scale.tolist(),
                        kind=kind,window=x.shape[1],epoch=at+1,hours=list(H)),path)
    with torch.no_grad():
        return model(x1[query]).numpy()/100,history


def run(windows=(12,6,24,48)):
    torch.set_num_threads(2)
    OUT.mkdir(exist_ok=True)
    data=load_analysis_inputs()
    assert data["loaded"]["UPPER_ANICUT"]["identity"]["verified"]
    a=data["qc"]["UPPER_ANICUT"][0]
    levels=f._readings(a)
    bounds=f.partitions(a)
    old=f.evaluate(a)
    assert old["_checkpoint"]["window"]==12
    saved={(r["origin"],r["horizon_hours"]):r for r in old["historical_predictions"]}
    rain_maps=[rain("UPPER_ANICUT",10.88861111,78.58),rain("MUSIRI",10.93805556,78.44027778)]
    times=list(levels)
    tr=[t for t in times if t<=bounds["train"][1]]
    high=float(np.quantile([levels[t] for t in tr],.9))
    scaler=old["_scaler"]
    values=np.array(list(levels.values())).reshape(-1,1)
    np.testing.assert_allclose(scaler.inverse_transform(scaler.transform(values)),values)
    assert scaler.data_max_[0]==max(levels[t] for t in tr) and scaler.data_min_[0]==min(levels[t] for t in tr)
    report=dict(fingerprint=old["data"]["data_fingerprint"],high_training_p90_m=high,
                reused_test=True,reserved="2026 NWDP",windows={},audit={})
    if 12 not in windows:
        report=json.loads((OUT/"report.json").read_text())
    for w in windows:
        parts=f.sample_parts(a,w,bounds)
        rows=sum(parts.values(),[])
        x,y,t=arrays(rows,levels,rain_maps)
        last=np.array([levels[k] for k in t])
        rising=x[:,-1,1]>0
        high_mask=last>=high
        for start,end in bounds.values():
            mask=(t>=start)&(t<=end)
            y[mask]=targets(y[mask],t[mask],end)
        # Two expanding-origin folds inside original training period. Stop on
        # the last 15% of each fit block, score only the next block.
        result=report["windows"][str(w)]={}
        for kind in ("LSTM","GRU","Ridge"):
            folds=[]
            for frac in (.6,.8,1.):
                calendar=[s["origin"] for s in parts["train"]]
                cut=calendar[round(len(calendar)*frac)-1] if frac<1 else tr[-1]
                inner=calendar[int(len(calendar)*frac*.85)-1]
                end=calendar[round(len(calendar)*.8)-1] if frac==.6 else tr[-1] if frac<1 else times[-1]
                train=t<inner
                stop=(t>=inner+w*hour)&(t<cut)
                query=(t>=cut+w*hour)&(t<end)
                assert stop.any() and query.any(), (w,frac,stop.sum(),query.sum())
                labels=targets(y,t,cut)
                labels[train]=targets(y[train],t[train],inner)
                labels[~(train|stop)]=np.nan
                p,history=fit(kind,x,labels,train,stop,query,OUT/f"{kind}_{w}.pt" if frac==1 else None)
                if frac<1:
                    actual=targets(y[query],t[query],end)
                    folds.append(dict(train_end=inner.isoformat(),stop_end=cut.isoformat(),end=end.isoformat(),
                        metrics=[f._metric(p[m,j],actual[m,j],np.zeros(m.sum())) for j in range(5)
                                 for m in [np.isfinite(actual[:,j])]]))
            result[kind]=dict(folds=folds,history=history,fit_windows=int(train.sum()),stop_windows=int(stop.sum()))
            if kind=="LSTM":
                predictions={}
            predictions[kind]=p
        # Pick architecture using rolling errors only, before scoring old test.
        winner=min(result,key=lambda k:np.mean([m["mae_m"] for fold in result[k]["folds"]
                   for m in fold["metrics"] if m["samples"]]))
        result["rolling_choice"]=winner
        result["metrics"]={}
        origins=t[query]
        outputs={}
        for j,h in enumerate(H):
            valid=np.isfinite(y[query,j])
            va=valid & (origins<=bounds["validation"][1])
            te=valid & (origins>=bounds["test"][0])
            # Match every method including original 12h on identical timestamps.
            te &= np.array([(k.isoformat(),h) in saved for k in origins])
            base=last[query][te]
            actual=base+y[query,j][te]
            metrics=result["metrics"][str(h)]={}
            orig=np.array([saved[k.isoformat(),h]["predicted_m"] for k in origins[te]])
            methods={"original":orig,"persistence":base,**{k:base+p[te,j] for k,p in predictions.items()}}
            for k,pr in methods.items():
                metrics[k]=f._metric(pr,actual,base)
                for label,m in [("rising",rising[query][te]),("high",high_mask[query][te])]:
                    metrics[k][label]=f._metric(pr[m],actual[m],base[m])
                if k in predictions and va.any():
                    vbase=last[query][va]
                    residual=y[query,j][va]-predictions[k][va,j]
                    lo,hi=np.quantile(residual,[.05,.95])
                    metrics[k]["validation"]=f._metric(vbase+predictions[k][va,j],vbase+y[query,j][va],vbase)
                    metrics[k]["coverage"]=float(np.mean((actual>=pr+lo)&(actual<=pr+hi))) if len(pr) else None
            for i,key in enumerate(origins[te]):
                assert abs(actual[i]-saved[key.isoformat(),h]["actual_m"])<1e-7
                outputs.setdefault(key.isoformat(),{})[str(h)]={"actual":actual[i],**{k:float(v[i]) for k,v in methods.items()}}
            if w==12:
                audit=report["audit"][str(h)]={"test_sd":float(actual.std()),"test_mean":float(actual.mean()),
                    "unique_days":len({k.date() for k in origins[te]}),"splits":{}}
                for name,part in parts.items():
                    pairs=f._pairs(part,levels,h,bounds[name][1])
                    delta=np.array([levels[s["origin"]+h*hour]-s["window"][-1] for s in pairs])
                    audit["splits"][name]=[len(delta),float(delta.mean()),float(delta.std())]
                interval=old["horizons"][j]["interval"]
                audit["interval"]=interval
        if w==12:
            for key in old["eligible_origins"]:
                replay=f.historical_forecast(old,a,key)
                for r in replay["predictions"]:
                    assert abs(outputs[key][str(r["horizon_hours"])]["original"]-r["predicted_m"])<.0001
        f._save_json(OUT/f"predictions_{w}.json",outputs)
        f._save_json(OUT/"report.json",report)
        print(w,winner,len(outputs),flush=True)


def research_run(observations, fingerprint):
    """Inference accepts only antecedent observations. Targets stay outside this function."""
    path=OUT/"report.json"
    if not path.exists():
        return None
    report=json.loads(path.read_text())
    if report["fingerprint"]!=fingerprint or len(observations)!=12:
        return None
    times=[datetime.fromisoformat(r["time"]) for r in observations]
    assert all(b-a==hour for a,b in zip(times,times[1:]))
    gauges=[rain("UPPER_ANICUT",10.88861111,78.58),rain("MUSIRI",10.93805556,78.44027778)]
    level=np.array([r["level_m"] for r in observations])
    x=np.array(features(level,[[g.get(t) for t in times] for g in gauges]))
    cp=torch.load(OUT/"LSTM_12.pt",map_location="cpu",weights_only=True)
    model=Direct("LSTM")
    model.load_state_dict(cp["state_dict"])
    model.eval()
    z=((x-cp["mean"])/cp["scale"]).clip(-10,10)
    with torch.inference_mode():
        delta=model(torch.tensor(z[None],dtype=torch.float32))[0].tolist()
    trial=report["windows"]["12"]
    saved=json.loads((OUT/"predictions_12.json").read_text())[times[-1].isoformat()]
    values=[float(level[-1]+d/100) for d in delta]
    for h,v in zip(H,values):
        if abs(v-saved[str(h)]["LSTM"])>.0001:
            raise ValueError("Research artifacts disagree. Re-run rolling evaluation.")
    return dict(model="LSTM_12.pt",epoch=cp["epoch"],metrics=trial["metrics"],
                history=trial["LSTM"]["history"],values=values,high=report["high_training_p90_m"],
                rolling_choice=trial["rolling_choice"],operational=False)


if __name__=="__main__":
    run()
