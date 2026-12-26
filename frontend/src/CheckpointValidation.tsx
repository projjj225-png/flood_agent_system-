import {useState} from "react"
import {ResponsiveContainer,LineChart,Line,XAxis,YAxis,Tooltip,Legend,BarChart,Bar,CartesianGrid} from "recharts"
import report from "./validation.json"
import {fmtTime,fmtShort} from "./format"

const blue="#1268b2",orange="#b45109",green="#007868"
const leads=[1,3,6,12,24]
const fmt=(x:number|null,d=2)=>x==null?"—":x.toFixed(d)
const overall=report.metrics.filter(r=>r.regime==="All")
const horizons=overall.filter(r=>r.model==="LSTM").map(r=>({...r,
 baseline:overall.find(b=>b.model==="Persistence"&&b.hours===r.hours)!.mae_cm}))
const loss=report.loss.map(([train,validation],i)=>({epoch:i+1,train,validation}))
const groups=["All","Stable","Rising","Falling","Rapid rise","High","Realized rise"]

export function CheckpointValidation({performance}:{performance:boolean}){
 const [lead,setLead]=useState(1)
 const [group,setGroup]=useState("All")
 const series=report.series[String(lead) as keyof typeof report.series]
 const h=horizons.find(v=>v.hours===lead)!
 const data=series.flatMap((r,i)=>{
  const t=Date.parse(r.time)
  const point={...r,t}
  return i&&t-Date.parse(series[i-1].time)>3600000?[{t:t-1800000,actual:null,lstm:null,persistence:null},point]:[point]
 })
 const bins=Array.from({length:14},(_,i)=>({label:i===0?"<−12":i===13?"≥12":String((i-7)*2),count:0}))
 series.forEach(r=>bins[Math.max(0,Math.min(13,7+Math.floor((r.lstm-r.actual)*50)))].count++)
 const scores=report.metrics.filter(r=>r.hours===lead&&r.regime===group)
 return <section className="box exercise research">
 <h2>Upper Anicut · LSTM_12.pt</h2>
 <p>Retrospective CWC evaluation · 2021–2025 · {report.accepted.toLocaleString("en-IN")} accepted of {report.rows.toLocaleString("en-IN")} station rows. Test period 25 Jun – 30 Dec 2025.</p>
 <div className="tools">{leads.map(n=><button key={n} aria-pressed={lead===n} onClick={()=>setLead(n)}>+{n} h</button>)}</div>
 <div className="riskMetrics"><div>Test origins<strong>{h.n}</strong></div><div>MAE<strong>{fmt(h.mae_cm)} cm</strong></div><div>RMSE<strong>{fmt(h.rmse_cm)} cm</strong></div><div>R²<strong>{fmt(h.r2,3)}</strong></div><div>Persistence MAE<strong>{fmt(h.baseline)} cm</strong></div></div>
 {!performance&&<>
 <h3>Observed and predicted levels · metres</h3>
 <ResponsiveContainer width="100%" height={310}><LineChart data={data} margin={{top:12,right:24}}>
 <CartesianGrid vertical={false} stroke="#dfe8ef"/><XAxis dataKey="t" type="number" domain={["dataMin","dataMax"]} tickFormatter={n=>fmtShort(new Date(n).toISOString()).slice(0,6)} minTickGap={45}/>
 <YAxis domain={["auto","auto"]} width={72}/><Tooltip labelFormatter={n=>fmtTime(new Date(Number(n)).toISOString())} formatter={n=>Number(n).toFixed(4)+" m"}/><Legend/>
 <Line dataKey="actual" name="Observed" stroke={blue} dot={{r:1.7}} isAnimationActive={false}/>
 <Line dataKey="persistence" name="Persistence" stroke={green} strokeDasharray="3 4" dot={{r:1}} isAnimationActive={false}/>
 <Line dataKey="lstm" name="LSTM" stroke={orange} dot={{r:1.4}} isAnimationActive={false}/>
 </LineChart></ResponsiveContainer>
 <small>Target times in IST. Gaps are excluded. Only continuous input and target sequences qualify.</small>
 </>}
 <h3>Forecast errors by lead · centimetres</h3>
 <ResponsiveContainer width="100%" height={245}><BarChart data={horizons}>
 <CartesianGrid vertical={false}/><XAxis dataKey="hours" tickFormatter={h=>"+"+h+" h"}/><YAxis/><Tooltip formatter={v=>fmt(Number(v))+" cm"}/><Legend/>
 <Bar name="LSTM MAE" dataKey="mae_cm" fill={blue}/><Bar name="Persistence MAE" dataKey="baseline" fill={orange}/><Bar name="LSTM RMSE" dataKey="rmse_cm" fill={green}/>
 </BarChart></ResponsiveContainer>
 <h3>Matched comparisons · +{lead} h</h3>
 <label>River conditions <select value={group} onChange={e=>setGroup(e.target.value)}>{groups.map(g=><option key={g}>{g}</option>)}</select></label>
 <div className="scroll"><table><thead><tr>{["Method","N","MAE cm","RMSE cm","Bias cm","R²","Direction %","MAE gain %","Coverage %","Width cm"].map(s=><th key={s}>{s}</th>)}</tr></thead>
 <tbody>{scores.map(r=><tr key={r.model}><td>{r.model}</td><td>{r.n}</td>{[r.mae_cm,r.rmse_cm,r.bias_cm,r.r2,r.direction_pct,r.mae_skill_pct,r.coverage_pct,r.width_cm].map((v,i)=><td key={i}>{fmt(v,i===3?3:2)}</td>)}</tr>)}</tbody></table></div>
 {!scores.length&&<p>No eligible observations for this condition.</p>}
 <small>Rising and falling use the last hour. Rapid rise starts at 5 cm/h. High means at least 74.951 m. Realized rise uses the future target only for scoring. MAE gain is relative to persistence. Candidate · {report.winner}.</small>
 <h3>Rising water · LSTM versus persistence</h3>
 <div className="scroll"><table><thead><tr><th>Lead</th><th>N</th><th>LSTM MAE cm</th><th>Persistence MAE cm</th><th>Direction %</th></tr></thead>
 <tbody>{report.metrics.filter(r=>r.regime==="Rising"&&r.model==="LSTM").map(r=><tr key={r.hours}><td>+{r.hours} h</td><td>{r.n}</td><td>{fmt(r.mae_cm)}</td><td>{fmt(report.metrics.find(b=>b.hours===r.hours&&b.model==="Persistence"&&b.regime==="Rising")!.mae_cm)}</td><td>{fmt(r.direction_pct)}</td></tr>)}</tbody></table></div>
 <h3>Uncertainty and limits</h3>
 <p>Original historical interval experiment · 90% target · {h.calibration_n} calibration samples · {fmt(h.width_cm)} cm wide · {fmt(h.coverage_pct)}% test coverage. Coverage falls well below target. Live prediction intervals are unavailable. No observed upward crossings of 75 or 75.6 m qualified for scoring. Flood warning recall remains unknown.</p>
 {performance&&<>
 <h3>Residual distribution · +{lead} h</h3><small>Prediction minus observation in cm. Bins start at the labelled value and span 2 cm, with open tails.</small>
 <ResponsiveContainer width="100%" height={220}><BarChart data={bins}><XAxis dataKey="label"/><YAxis allowDecimals={false}/><Tooltip/><Bar dataKey="count" name="Origins" fill={blue}/></BarChart></ResponsiveContainer>
 <h3>Training and validation loss</h3><small>Original smooth L1 loss on centimetre changes. Validation here is the internal early stopping block. Selected epoch 23.</small>
 <ResponsiveContainer width="100%" height={235}><LineChart data={loss}><XAxis dataKey="epoch"/><YAxis/><Tooltip/><Legend/><Line dataKey="train" name="Training" stroke={blue}/><Line dataKey="validation" name="Validation" stroke={orange}/></LineChart></ResponsiveContainer>
 </>}
 </section>
}
