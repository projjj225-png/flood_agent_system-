import {useState} from "react"
import {LineChart,Line,ResponsiveContainer,CartesianGrid,XAxis,YAxis,Tooltip,Legend} from "recharts"
import report from "./extended-summary.json"
import "./extended.css"

const pct=(v:number)=>(v*100).toFixed(2)+"%"
const names=["State only","State + trust","State + trust + evidence"]
const colors=["#63758e","#3966a9","#097866"]
const counts=(v:number)=>v.toLocaleString("en-US")
const {methods,labels,metrics:m,plan}=report
function strip(rows:{hour:number;value:string}[]){
 return <div className="ev-strip">{rows.map((s,i)=>{
   if(i&&rows[i-1].value===s.value)return null
   const end=rows.find(r=>r.hour>s.hour&&r.value!==s.value)?.hour??rows.length
   return <span key={s.hour} data-state={s.value} style={{flexGrow:end-s.hour}}>
     <b>{s.value}</b> h{s.hour}{end>s.hour+1?"–"+(end-1):""}</span>
 })}</div>
}
export function ExtendedEvaluation(){
 const [index,select]=useState(2)
 const method=methods[index]
 return <section className="box exercise research evaluation">
 <div className="ev-head"><h2>Research Evaluation</h2>
 <a download href="/extended/EXTENDED_RESEARCH.csv">Export decision CSV ↓</a></div>
 <p>Controlled authorization replay · synthetic inputs · offline results. Agreement with a prototype policy does not establish operational safety.</p>
 <div className="riskMetrics">{[["Scenarios",report.scenarios.length],["Independent runs",report.runs],["Hourly snapshots",report.cycles],["Decisions per method",report.decisions],["Proposed disagreements",report.disagreements]].map(([k,v])=><div key={k}>{k}<strong>{counts(Number(v))}</strong></div>)}</div>
 <div className="ev-grid">
 <article><h3>Authorization accuracy</h3><small>Paired snapshots · 95% cluster bootstrap intervals</small>
 {methods.map((v,i)=><div key={i} className="ev-bar">{names[i]} <b>{pct(v.accuracy)}</b>
 <div><div style={{background:colors[i],width:pct(v.accuracy)}}/></div>
 <small>{v.intervals.accuracy.map(pct).join(" – ")} · {counts(v.correct)} correct</small></div>)}</article>
 <article><h3>Confusion matrix</h3><select aria-label="Authorization method" value={index} onChange={e=>select(Number(e.target.value))}>
 {names.map((name,i)=><option value={i} key={i}>{name}</option>)}</select>
 <div className="scroll"><table><thead><tr><th>Expected ↓</th>{labels.map(k=><th key={k}>{k}</th>)}</tr></thead>
 <tbody>{method.matrix.map((row,i)=><tr key={i}><th>{labels[i]}</th>{row.map((v,j)=><td key={j} style={{background:i===j?"#dcf4ec":v?"#ffedcf":undefined}}>{counts(v)}</td>)}</tr>)}</tbody></table></div>
 <small>Columns show issued decisions. Escalation requests human review.</small></article></div>
 <h3>Performance metrics</h3><div className="scroll"><table><thead><tr>{["Policy","Accuracy","Macro precision","Macro recall","Macro F1","False authorization","False restriction"].map(k=><th key={k}>{k}</th>)}</tr></thead>
 <tbody>{methods.map((v,i)=><tr key={i}><th>{names[i]}</th>
 {[v.accuracy,v.macro_precision,v.macro_recall,v.macro_f1].map((k,j)=><td key={j}>{pct(k)}</td>)}
 <td>{pct(v.false_authorization)} · {v.false_allows}/{v.non_allow_n}</td>
 <td>{pct(v.false_restriction)} · {v.false_denials}/{v.allow_n}</td></tr>)}</tbody></table></div>
 <h3>Conflict detection and reverification</h3>
 <p>Precision {pct(m.conflict_precision.mean)} · Recall {pct(m.conflict_recall.mean)} · {m.conflict_recall.n} conflict hours across {m.episode_recall.clusters} runs · {m.recheck_success.total}/{m.recheck_success.n} rechecks resolved. Repeated hours share a fault episode.</p>
 <h3>Trust degradation and recovery</h3>
 <small>Permission revocation · seed {plan.seeds[0]} · trust points by simulated hour</small>
 <ResponsiveContainer width="100%" height={250}><LineChart data={report.trace} margin={{right:18,top:12}}>
 <CartesianGrid vertical={false} stroke="#dce6ef"/><XAxis dataKey="hour"/><YAxis domain={[0,100]} width={40}/><Tooltip/><Legend/>
 {["river","weather","traffic"].map((k,i)=><Line key={k} dataKey={k} stroke={["#245fb5","#bb630b","#087764"][i]} strokeWidth={2} dot={false} isAnimationActive={false}/>)}
 </LineChart></ResponsiveContainer>
 <h3>Permission revocation timeline</h3><small>Coordinator monitoring report · same run</small>
 {strip(report.trace.map(r=>({hour:r.hour,value:r.permission})))}
 <h3>Disaster lifecycle</h3><small>Separate original lifecycle replay · {report.lifecycle.length} hourly snapshots</small>
 {strip(report.lifecycle.map(r=>({hour:r.hour,value:r.state})))}
 <p>Same-cycle changes are recorded as zero simulated hours. Mean transition span {m.transition_h.mean.toFixed(2)} h across {m.transition_h.n} transitions. Processing p95 {m.processing_ms.p95.toFixed(3)} ms per offline snapshot.</p>
 <details><summary>Experiment configuration, seeds and sensitivity</summary>
 <p>{plan.version} · {plan.hours} hours per run · seeds {plan.seeds.join(", ")} · {plan.bootstrap} stratified resamples · bootstrap seed {plan.bootstrap_seed}</p>
 <p>{plan.evidence}</p><p>{report.scenarios.join(" · ")}</p>
 <div className="scroll"><table><thead><tr><th>Parameter</th><th>Value</th><th>State only</th><th>State + trust</th><th>Proposed</th><th>Macro F1</th></tr></thead>
 <tbody>{report.sensitivity.map((r,i)=><tr key={i}><td>{r.parameter}</td><td>{r.value}</td>{[r.state_only,r.state_trust,r.proposed,r.macro_f1].map((v,j)=><td key={j}>{pct(v)}</td>)}</tr>)}</tbody></table></div></details>
 </section>
}
