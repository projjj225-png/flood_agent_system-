import {useEffect,useState,type ReactNode} from "react"
import {fmtTime} from "./format"
import type {DashboardDoc} from "./types"
export function readable(s:string){
 const names:Record<string,string>={NOT_CHECKED:"Independent verification unavailable",RECOVERING_AFTER_VALIDATION_FAILURE:"Trust recovering after validation failure",TRAFFIC_TIMESTAMP_MISSING:"Recent traffic information unavailable",SIMULATED_AGREEMENT:"Synthetic sources agree",SIMULATED:"Synthetic sensor"}
 return s.replace(/\b[A-Z]+(?:_[A-Z0-9]+)+\b|\bSIMULATED\b/g,k=>names[k]??k.replace(/_/g," ").toLowerCase())
}
export function EvidenceIds({ids}:{ids:string[]}){
 const [message,set]=useState("")
 return <>{ids.length?ids.map(id=><span className="identifier" key={id}><details><summary>{id.slice(0,10)}…</summary><code>{id}</code></details>
 <button onClick={async()=>{try{await navigator.clipboard.writeText(id);set("Copied")}catch{set("Expand to copy manually")}}}>Copy</button></span>):"—"}<small role="status">{message}</small></>
}
type Entry=Record<string, string|number|boolean|string[]|null>
type Score={current:number;previous:number|null;maximum:number;delta:number|null;reason:string;factors:Record<string,number>}
export type Control={
 summary?:Entry;matrix:Entry[];rules:Entry[];events:Entry[];conflicts:Entry[];reviews:Entry[];
 quality:{hydrology:boolean;routes:boolean;overall:number;hydro_trust:number;route_trust:number}
 scores:Record<string,Score>
 outlook:{rate:number;current:number;future:number;distances:{warning:number;danger:number};rows:Entry[];model:string;missing:{item:string;reason:string}[]}
}
const value=(v:Entry[string])=>v==null?"—":Array.isArray(v)?v.join(", ")||"—":typeof v==="boolean"?v?"Yes":"No":typeof v==="number"?String(+v.toFixed(5)):readable(v)
function cell(k:string,v:Entry[string]){
 if(v&&(["id","primary","secondary"].includes(k)||Array.isArray(v)&&k==="evidence"))return <EvidenceIds ids={Array.isArray(v)?v:[String(v)]}/>
 if(typeof v==="string"&&/^\d{4}-\d\d-\d\dT/.test(v))return fmtTime(v)
 return value(v)
}
function Table({rows,cols}:{rows:Entry[];cols:string}){
 const fields=cols.split(" ")
 const permissions=cols.startsWith("agent capability previous")
 return rows.length?<div className={permissions?"scroll permission-grid":"scroll"} tabIndex={permissions?0:undefined} role={permissions?"region":undefined} aria-label={permissions?"Scrollable capability decisions":undefined}><table><thead><tr>{fields.map(k=><th key={k}>{k.split("_").join(" ")}</th>)}</tr></thead>
 <tbody>{rows.map((r,i)=><tr key={i}>{fields.map(k=><td key={k}>{cell(k,r[k])}</td>)}</tr>)}</tbody></table></div>:<small>No records for this source.</small>
}
function Box({title,children}:{title:string;children:ReactNode}){
 return <section className="box exercise research"><h2>{title}</h2>{children}</section>
}

export function Research({c,page,dev,refresh,d}:{d:DashboardDoc;c:Control;page:number;dev:boolean;refresh:()=>void}){
 const [message,set]=useState("")
 const q=c.quality,o=c.outlook,k=d.risk
 const distance=(n:number|null)=>n==null?"Unavailable":Math.abs(n*100).toFixed(1)+" cm "+(n<0?"above":n>0?"below":"at threshold")
 async function decide(id:string,status:string){
   const response=await fetch("/api/review",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({id,status,developer:dev})})
   set(response.ok?"Local review recorded. No action was executed.":"Request expired or unavailable.")
   refresh()
 }
 const scopes=c.reviews.filter(r=>r.active&&r.status==="PENDING")
 return <>
 {(page===3||dev)&&<>
 <Box title="Decision-specific evidence">
 <p>Hydrology {q.hydro_trust} · {q.hydrology?"Eligible":"Restricted"}　 Routes {q.route_trust} · {q.routes?"Usable":"Restricted"}　 Monitoring {q.overall}</p>
 <details><summary>Trust factors by agent</summary>
 <Table rows={Object.entries(c.scores).map(([agent,s])=>({agent,current:s.current,previous:s.previous,change:s.delta,maximum:s.maximum,reason:s.reason,...s.factors}))} cols="agent previous current change maximum reason freshness quality provenance completeness timestamps history consistency conflict cap"/>
 <small>Factors are weighted points. History adjusts provenance. Missing independent comparisons receive partial internal-check credit only.</small></details></Box>
 <Box title="Verification matrix">
 {c.summary&&<><h3>Current checks</h3><Table rows={[c.summary]} cols="performed passed failed degraded unavailable"/>
 <h3>Conflict history · latest 40</h3><Table rows={[c.summary]} cols="detected resolved pending"/><small>Pending includes unresolved conflicts awaiting fresh corroboration.</small></>}<p>Context from rainfall and predictions cannot corroborate a gauge.</p>
 <details><summary>Individual checks and evidence IDs</summary><Table rows={c.matrix} cols="check agent observed expected result reason id"/></details></Box>
 </>}
 {page===4&&<>
 <Box title="Current flood risk">
 <div className="riskMetrics">{[["Flood risk",k?.risk_level],["Evidence confidence",k?.evidence_quality?.confidence],["River level",d.river?.level?.value_m==null?"Unavailable":d.river.level.value_m.toFixed(3)+" m"],["Warning",distance(o.distances.warning)],["Danger",distance(o.distances.danger)]].map(([name,v])=><div key={name}>{name}<strong>{v??"Unknown"}</strong></div>)}</div>
 <small>{d.river?.thresholds?.threshold_is_official?"Official thresholds":d.hybrid?"Prototype thresholds":"Official thresholds unconfirmed"} · {k?.risk_level_meaning}</small></Box>
 <Box title="Future risk outlook">
 <p>River change {o.rate??"—"} m/h</p>
 <p>Current precipitation {o.current??"—"} mm · next 24 h {o.future??"—"} mm · {o.model??"Forecast unavailable"}</p>
 <Table rows={o.rows} cols="hours level direction mae warning danger"/>
 {o.rows.some(v=>v.warning==="At or above"||v.danger==="At or above")&&<p>Forecast levels reach a threshold. Increase monitoring and seek independent observations. This projection cannot confirm a current measurement or authorize emergency action.</p>}
 <small>Level and historical mean absolute error (MAE) are in metres. MAE measures the average size of past errors at each horizon. The direction label uses validation residuals and sample support. MAE describes historical error. It is neither a confidence interval nor a flood probability. Forecasts cannot change observed state.</small>
 </Box><Box title="Contributing factors">
 {k?.risk_factors?.map((f,i)=><p key={i}>{readable(f.description??f.factor??f.rule_id)}</p>)}
 <h3>Missing evidence</h3>{o.missing?.length?o.missing.map((m,i)=><p key={i}>{readable(m.item.replace(/_/g," "))} · {readable(m.reason??"Unavailable")}</p>):"None reported"}
 <h3>Recommended monitoring</h3>{!k?.recommended_monitoring_actions?.length&&"No additional actions reported."}{k?.recommended_monitoring_actions?.map(a=><p key={a.code}>{readable(a.description??a.code)}</p>)}
 </Box></>}
 {(page===6||dev)&&<Box title="Decision support permissions">
 <p>Actual trust is the lowest score across required agents. Approval is local only.</p>
 <Table rows={c.rules} cols="agent capability previous decision actual required evidence approval reason"/></Box>}
 {([4,6].includes(page)||dev)&&<Box title="Human review requests">
 <p>{scopes.length} pending · {scopes.map(r=>r.capability).join(" · ")||"No new escalations"} · local acknowledgements never grant emergency authority.</p>
 {message&&<p role="status">{message}</p>}
 {c.reviews.map(r=><details key={String(r.id)} open={Boolean(r.active)&&r.status==="PENDING"}>
 <summary>{value(r.capability)} · {value(r.status)} · {fmtTime(String(r.time))}</summary>
 <div>Affected agent · {value(r.agent)}　Reason · {value(r.reason)} · <EvidenceIds ids={[String(r.id)]}/></div>
 <div>Supporting evidence <EvidenceIds ids={r.supporting as string[]}/></div><div>Contradicting evidence <EvidenceIds ids={r.contradicting as string[]}/></div>
 <p>Resolution time · {fmtTime(r.decided_at as string)}　Reviewer decision · {value(r.decision)}</p>
 {r.active&&r.status==="PENDING"&&<div className="tools">{["Approved","Rejected"].map(v=><button key={v} onClick={()=>void decide(String(r.id),v)}>{v==="Approved"?"Approve review":"Reject review"}</button>)}</div>}
 </details>)}</Box>}
 {([3,9].includes(page)||dev)&&<Box title="Conflict history"><Table rows={c.conflicts} cols="time claim difference attempts status closed primary secondary id"/></Box>}
 {([6,9].includes(page)||dev)&&<Box title="Permission changes and revocations">
 <Table rows={c.events} cols="time agent capability previous decision revoked before after reason evidence"/></Box>}
 </>
}

type Report={status:string;metrics?:Entry;counts:Record<string,{correct:number;incorrect:number}>;probes:Entry[];rows:Entry[];cases:{name:string;transitions:string[];final:Entry}[]}
export function Experiments(){
 const [report,set]=useState<Report>()
 useEffect(()=>{
   const c=new AbortController()
   const load=()=>fetch("/api/research",{signal:c.signal}).then(r=>r.json()).then(set).catch(()=>{})
   void load()
   const timer=setInterval(()=>void load(),3000)
   return ()=>{c.abort();clearInterval(timer)}
 },[])
 async function run(){
   const r=await fetch("/api/research",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})
   if(r.ok)set(await r.json())
 }
 const m=report?.metrics
 return <Box title="Automated research demonstration">
 <div className="tools"><button disabled={report?.status==="Running"} onClick={()=>void run()}>Run 14 isolated trials</button>
 <b>{report?.status}</b>{m&&<a href="/api/research.csv">Export experiment CSV</a>}</div>
 <small>Separate database and accelerated test clock. No external calls or dispatch. The comparison uses predeclared decisions and the same input stream.</small>
 {m&&report&&<>
 <h3>Lifecycle · Normal → {report.cases[10].transitions.join(" → ")}</h3>
 <p>{value(m.cycles)} cycles in {value(m.seconds)} s · {value(m.conflicts)} conflicts · {value(m.false_conflicts)} false · {value(m.missed)} missed</p>
 <p>Immediate resolutions {value(m.resolved)} / {value(m.rechecks)} ({value(m.success_pct)}%) · later agreement {value(m.later_agreement)} · maximum trust loss {value(m.max_trust_drop)} · completed recovery times {value(m.recovery_hours)} test hours</p>
 <p>Mean processing time from input injection · conflict {value(m.conflict_ms)} ms · revocation {value(m.revocation_ms)} ms · transition {value(m.transition_ms)} ms</p>
 <Table rows={Object.entries(report.counts).map(([policy,c])=>({policy,...c}))} cols="policy correct incorrect"/>
 <details><summary>All expected and actual decisions</summary><Table rows={report.probes} cols="case hour capability expected state_only state_trust proposed passed"/></details>
 <details open><summary>Emergency conflict and restoration</summary><Table rows={report.rows.filter(r=>r.case==="Disaster lifecycle"&&(r.transition||r.conflict||[15,22].includes(Number(r.hour))))} cols="hour state risk trust conflict recheck review emergency_draft revoked"/></details>
 <details><summary>Trial observations and evidence</summary>{report.rows.filter(r=>r.probes!=="[]").map(r=>
 <details key={String(r.case)+r.hour}><summary>{value(r.case)} · hour {value(r.hour)} · {value(r.state)} · {value(r.risk)}</summary>
 <p>Temperature {value(r.temperature)} °C</p>
 <Table rows={Object.entries(JSON.parse(String(r.inputs)) as Record<string,number|null>).map(([agent,reading])=>({agent,reading,unit:({river:"m",weather:"mm",traffic:"blocked routes"} as Record<string,string>)[agent],trust:JSON.parse(String(r.scores))[agent]}))} cols="agent reading unit trust"/>
 <Table rows={Object.entries(JSON.parse(String(r.checks)) as Record<string,string>).map(([check,result])=>({check,result}))} cols="check result"/>
 </details>)}</details>
 <details><summary>All scenarios</summary><Table rows={report.cases.map(c=>c.final)} cols="case hour state risk trust review route_review"/></details>
 </>}
 </Box>
}
