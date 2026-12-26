import validation from "./validation.json"
import {readable,EvidenceIds} from "./Research"
import {useState} from "react"
import {LineChart, Line, ReferenceLine, XAxis, YAxis, Tooltip, ResponsiveContainer} from "recharts"
import {fmtTime,fmtShort} from "./format"
import type {DashboardDoc,WeatherBlock,LLMReview} from "./types"

export type Session = {
 permissions_log?:Record<string,{at:string;previous:string|null}>;
 replayed?:string[];mode?:string; applied?:string; seed_until?:string; sensor_ist?:string; min_trust?:number;
 forcing?:Record<string,number>|null;
 review?:LLMReview & {reviewed_at:string}; id:string; scenario:number; scenarios:string[]; running:boolean; speed:number; hour:number;
 eligible:boolean; release:number; rate:number|null; check:string; conflicts:number;
 actual?:WeatherBlock; permissions:Record<string,string>;
 series:[string,number|null][];
 request?:{id:string; time:string; detail:string; evidence:string[]; status:string};
 transitions:{time:string;previous:string;state:string;reason:string[];evidence:string[]}[];
 timeline:{time:string;level:number|null;state:string;risk:string;trust:number;verified:boolean;changes:string[]}[];
 forecast?:{origin:string;model:string;rows:{time:string;hours:number;level:number;trend:string;persistence:number;interval?:number[]}[]}
}

function Weather({w}:{w?:WeatherBlock}) {
 const c=w?.current?.values
 const rain=w?.hourly?.filter(h=>h.kind==="FORECAST").slice(0,24)??[]
 const total=rain.length===24 && rain.every(h=>h.precipitation_mm!=null)
   ? rain.reduce((s,h)=>s+h.precipitation_mm!,0).toFixed(1):"—"
 return <span>{fmtTime(w?.retrieved_at)} · {c?.temperature_2m??"—"} °C · {c?.relative_humidity_2m??"—"}% RH · precipitation {c?.precipitation??"—"} mm · previous 24 h {w?.rainfall?.["24h"]?.precipitation?.total??"—"} mm · next 24 h {total} mm</span>
}

function SensorHealth({d}:{d:DashboardDoc}){
 const sensor=d.health?.["Hybrid sensor"]
 if(!sensor)return null
 const minutes=sensor.restart?Math.max(0,Math.floor((Date.now()-Date.parse(sensor.restart))/60000)):null
 return <div>
 <p>Scheduler · {d.scheduler_status??"Checking"} · uptime {minutes==null?"—":Math.floor(minutes/60)+" h "+minutes%60+" min"} · last restart {fmtTime(sensor.restart)}</p>
 <p>Last successful observation {fmtTime(sensor.success)} · next scheduled {fmtTime(sensor.next)}</p>
 <p>48-hour window · {sensor.collected??"—"} collected · {sensor.reconstructed??"—"} reconstructed after gaps · {sensor.initialized??"—"} initialization · {sensor.missing??"—"} missing</p>
 {sensor.last_gap&&<p>Last collection gap · {fmtTime(sensor.last_gap[0])} to {fmtTime(sensor.last_gap[1])} · {sensor.last_gap[2]} missed slots</p>}
 <p>Last collection or evaluation failure · {sensor.failure??"None reported since restart"}</p>
 {sensor.model_since&&<p>Updated sensor model since {fmtTime(sensor.model_since)}. Earlier values retain their original history.</p>}
 </div>
}

export function SourcePanel({d,page}:{d:DashboardDoc;page:number}){
 if(!d.snapshot_id)return null
 const weather=d.weather_estimate,est=weather?.predictions?.[0],six=(d.primary??d.exercise?.forecast)?.rows.find(x=>x.hours===6)
 const live=d.lstm_forecast?.live.find(x=>x.horizon_hours===6&&x.published&&x.status==="FORECAST")
 const names=Object.entries(d.trust?.agents??{}).filter(([,a])=>a.present).map(([k])=>k)
 const x=d.exercise
 return <section className="box exercise" data-snapshot={d.snapshot_id}>
 <div className="tools">{!d.monitored&&<b className="tag">{d.is_simulated?"Developer scenario":"Live"}</b>}
 <span className="tag">{x?"Synthetic sensor":d.river?.level?.role==="CURRENT_VERIFIED"?"Measured":"Gauge · last known only"}</span>
 <span className="tag">{d.hybrid||!x?"Open-Meteo":"Scenario weather"}</span>
 </div>
 {page===8&&d.validation_metrics&&<>
 <h3>Upper Anicut · chronological checkpoint tests</h3>
 <p>Earlier benchmark only. This older gauge model uses recursive predictions. LSTM_12.pt uses direct residuals. Weather LSTM uses direct outputs and retrospective reanalysis. Historical issue times are unverified. Shared rainfall inputs cannot verify a sensor.</p>
 <div className="scroll"><table><thead><tr>{["Model","Lead","N","MAE m","RMSE m","R²","Paired N","Paired MAE m","Persistence m","Coverage","Width m","Direction","Seasonal m","Muted m"].map(k=><th key={k}>{k}</th>)}</tr></thead>
 <tbody>{Object.entries(d.validation_metrics).flatMap(([name,rows])=>Object.entries(rows).map(([lead,row])=>
 <tr key={name+lead}><td>{name}</td><td>{lead} h</td><td>{row.samples}</td>
 {["mae_m","rmse_m","r2","paired_samples","paired_mae","persistence_mae","coverage","width_m","directional_accuracy","seasonal_mae","muted_mae"].map(k=>
 <td key={k}>{row[k]==null?"—":k==="paired_samples"?row[k]:["coverage","directional_accuracy"].includes(k)?(row[k]*100).toFixed(1)+"%":row[k].toFixed(3)}</td>)}</tr>))}</tbody></table></div>
 <small>Persistence and direction require observed origin levels. Muted MAE replaces weather features with training means. Gauge interval coverage is poor. Neither model demonstrates reliable directional skill.</small>
 </>}
 {page===0&&<>
 <div className="decision"><span>Last measured · {fmtShort(d.last_gauge?.observed_at)} <b>{d.last_gauge?.value_m??"—"} m</b></span>
 <span>Estimated · real clock · {weather?.method??"Waiting"} <b>{est?.predicted_m?.toFixed(3)??"—"} m</b> · {fmtShort(est?.time)}</span>
 <span>{d.primary?.fallback_reason?d.primary.model:"Gauge forecast"} +6 h · <b>{six?.level?.toFixed(3)??live?.predicted_level_m?.toFixed(3)??"Withheld"} {six||live?"m":""}</b> {six?.trend}</span></div>
 <div>Active evidence agents · {names.join(", ")||"None"} · river trend {d.river?.trend?.direction??"Unavailable"} · {d.river?.trend?.rate_of_change_m_per_hour??"—"} m/h</div>
 {(!x||d.monitored)&&<Weather w={d.weather}/>}</>}
 {d.monitored&&<Verification d={d} page={page}/>}
 {d.hybrid&&[0,1].includes(page)&&<small>Rainfall totals · {x?.forcing?[1,3,6,12,24].map(n=>n+" h "+x.forcing![n+"h"]+" mm").join(" · "):"Unavailable"}</small>}
 {[0,1].includes(page)&&<details open={page===1}><summary>Data source health · {Object.values(d.health??{}).filter(s=>s.status!=="OK").length} need attention</summary>
 <SensorHealth d={d}/>
 <div className="scroll"><table><thead><tr><th>Source</th><th>Status</th><th>Last attempt IST</th><th>Last success IST</th><th>Next refresh IST</th></tr></thead><tbody>
 {Object.entries(d.health??{}).map(([k,v])=><tr key={k}><td>{k==="Hybrid sensor"?"Synthetic sensor":k}</td><td>{v.status}</td><td>{fmtTime(v.attempt)}</td><td>{fmtTime(v.success)}</td><td>{fmtTime(v.next)}</td></tr>)}</tbody></table></div>
 </details>}</section>
}

function Verification({d,page}:{d:DashboardDoc;page:number}){
 return <>
 {!d.eligible&&<p role="status">Evidence incomplete · sensitive permissions restricted</p>}
 {page===1&&<p>Open-Meteo model · wind {d.weather?.current?.values?.wind_speed_10m??"—"} km/h · surface soil moisture {d.weather?.soil_moisture??"—"} m³/m³</p>}
 {[0,3].includes(page)&&<div className="tools">{d.verification?.map(v=>{
 const prev=d.previous_scores?.[v.agent_id]
 return <span className="tag" key={v.agent_id} title={v.reason}>{v.agent_id} · {readable(v.verification_status)} · {v.confidence}
 {page===3&&<> · {readable(v.comparison??"")} · previous {prev??"—"} · Δ {prev==null?"—":(v.confidence-prev).toFixed(2)}</>}</span>})}</div>}
 {page===3&&<><h3>Agent trust · recent observations</h3>
 <ResponsiveContainer width="100%" height={190}><LineChart data={d.trust_history}>
 <XAxis dataKey="time" tickFormatter={fmtShort} minTickGap={60}/><YAxis domain={[0,100]}/><Tooltip labelFormatter={v=>fmtTime(String(v))}/>
 {["river","weather","traffic"].map((k,i)=><Line key={k} dataKey={k} stroke={["#096cc1","#008276","#c35a0a"][i]} isAnimationActive={false}/>)}</LineChart></ResponsiveContainer>
 {d.verification?.map(v=><p key={v.agent_id}>{v.agent_id} · {readable(v.reason??"")}</p>)}</>}
 {page===5&&<p>Previous state · {d.state?.persisted?.last_transition?.from??"—"} · Confirmed since {fmtTime(d.state?.persisted?.entered_at)}
 {d.state?.persisted?.entered_at&&" · "+Math.max(0,(Date.now()-Date.parse(d.state.persisted.entered_at))/3600000).toFixed(1)+" h"} · {d.state?.evaluation?.reason}</p>}
 {page===6&&!d.control&&<section><h2>Decision support permissions · {d.state?.persisted?.state??"Unconfirmed"}</h2>
 <div className="scroll"><table><thead><tr>{["Agent","Capability","Decision","Reason","Trust","Evidence required","Approval","Evaluated IST"].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {Object.entries(d.permissions??{}).map(([name,decision])=>{
 const parts=name.split(" · "),collection=/monitor$|collect evidence|reverify/.test(name),routes=name.startsWith("Traffic")||name.includes("evacuation"),external=name.startsWith("Real "),threshold=d.exercise?.min_trust??60
 const reason=external?"External actions disabled":decision==="ESCALATE"?"Operator review needed":decision==="BLOCK"?"Inactive in this state":decision==="RESTRICT"?routes?"Verified routes and eligible evidence required":name.endsWith("forecast")&&!d.primary?.model.includes("LSTM")?"Missing model or hourly inputs":"Evidence or trust gate failed":collection?"Monitoring and verification":"State and evidence gates passed"
 return <tr key={name}><td>{parts.length>1?parts[0]:"Coordinator"}</td><td>{parts[parts.length-1]}</td><td><b>{decision}</b></td><td>{reason}</td>
 <td>{external||collection||name==="Human review"?"—":"≥ "+threshold}</td><td>{collection?"Collection":routes?"Gauge, weather and usable routes":external?"Ineligible":"Gauge and weather"}</td>
 <td>{external?"Disabled":decision==="ESCALATE"||/propos|evacuation/.test(name)?"Human":"—"}</td><td>{fmtTime(d.generated_at)}</td></tr>})}
 </tbody></table></div></section>}
 </>
}

const category=(h:number)=>h<=6?"Short-term forecast":h===12?"Extended forecast":"Experimental outlook"
const fixed=(n:number|null|undefined,d=2)=>n==null?"—":n.toFixed(d)
export function Performance({d}:{d:DashboardDoc}){
 const historic=validation.metrics.filter(m=>m.model==="LSTM"&&m.regime==="All")
 return <section className="box exercise research">
 <h2>Rolling forecast performance</h2>
 <p>Latest 100 matched LSTM outcomes per source and horizon. Errors use the forecast minus the later reading. Records from before source and session checks were introduced are excluded. A dash means no compatible outcome has arrived.</p>
 {["CWC","SIMULATED"].map(source=>{
 const scores=d.forecast_performance?.filter(r=>r.source===source)??[]
 return <div key={source}><h3>{source==="CWC"?"Genuine CWC measurements":"Synthetic sensor"}</h3>
 <div className="scroll"><table><thead><tr><th>Lead</th><th>Matched</th><th>MAE cm</th><th>RMSE cm</th><th>Bias cm</th></tr></thead>
 <tbody>{historic.map(m=>{
 const s=scores.find(r=>r.hours===m.hours)
 return <tr key={m.hours}><td>+{m.hours} h</td><td>{s?.n??0}</td><td>{fixed(s?.mae_cm)}</td><td>{fixed(s?.rmse_cm)}</td><td>{fixed(s?.bias_cm)}</td></tr>})}</tbody></table></div></div>})}
 <h3>Historical CWC backtest · 2025 test period</h3>
 <p>Original rainfall availability. Historical errors describe retrospective performance and exclude current sensor outcomes.</p>
 <div className="scroll"><table><thead><tr><th>Lead</th><th>N</th><th>MAE cm</th><th>RMSE cm</th><th>R²</th><th>Persistence MAE cm</th><th>Direction agreement</th></tr></thead>
 <tbody>{historic.map(m=><tr key={m.hours}><td>+{m.hours} h</td><td>{m.n}</td><td>{fixed(m.mae_cm)}</td><td>{fixed(m.rmse_cm)}</td><td>{fixed(m.r2,4)}</td><td>{fixed(validation.metrics.find(v=>v.model==="Persistence"&&v.hours===m.hours&&v.regime==="All")?.mae_cm)}</td><td>{fixed(m.direction_pct)}%</td></tr>)}</tbody></table></div>
 </section>
}

export function Primary({d}:{d:DashboardDoc}){
 const [lead,pick]=useState(6)
 const f=d.primary,r=d.river
 const direction=(trend:string)=>trend==="Direction uncertain"?"Direction uncertain":"Numerical direction only"
 const selected=f?.rows.find(v=>v.hours===lead)
 const history=d.exercise?.series.map(([time,level])=>({time,level}))??r?.series?.points?.map(p=>({time:p.time,level:p.level_m}))??[]
 const now=Date.parse(d.observation!.timestamp)
 if(!f||!selected)return <section className="box exercise">Forecast unavailable · waiting for 12 consecutive valid hourly readings.</section>
 const replay=new Set(d.exercise?.replayed??[])
 const seeded=(time:string)=>Boolean(d.exercise?.seed_until&&Date.parse(time)<Date.parse(d.exercise.seed_until))
 const chart=[...history.map(p=>({...p,t:Date.parse(p.time),reconstructed:replay.has(p.time)||seeded(p.time)?p.level:null,forecast:Date.parse(p.time)===Date.parse(f.origin)?p.level:null})),
 ...f.rows.map(v=>({time:v.time,t:Date.parse(v.time),level:null,forecast:v.level}))].sort((a,b)=>a.t-b.t)
 return <section className="box exercise">
 <div className="tools">{f.rows.map(v=><button key={v.hours} aria-pressed={lead===v.hours} onClick={()=>pick(v.hours)}>{v.hours}h</button>)}<strong>{f.model} · {f.inputs.length===1?"Latest observation only · LSTM waiting for 12 consecutive hours":f.inputs.length+" hourly inputs"}</strong></div>
 <div className="riskMetrics">
 <div>Current level<strong>{d.observation?.river_level_m??"—"} m</strong></div>
 <div>Current trend<strong>{r?.trend?.direction??"Unknown"}</strong>{r?.trend?.rate_of_change_m_per_hour??"—"} m/h</div>
 <div>+{lead} h predicted level<strong>{selected.level.toFixed(5)} m</strong>{selected.expired?"Elapsed target":""}</div>
 <div>Change from origin<strong>{selected.change_cm.toFixed(3)} cm</strong>{selected.movement??"—"}</div>
 <div>Directional reliability<strong>{direction(selected.trend)}</strong></div>
 <div>Input data quality<strong>{f.input_quality??"Unknown"}</strong>{f.collected??"—"} collected · {f.reconstructed??"—"} reconstructed</div>
 </div>
 <p>{category(lead)} · Derived forecast · {selected.reliability?"Validation movement threshold "+fixed(selected.reliability.floor_cm,3)+" cm":"Validation unavailable"}</p>
 <p>Sensor {fmtTime(d.observation?.timestamp)} · Hourly origin {fmtTime(f.origin)} · Calculated {fmtTime(f.updated_at)}</p>
 {f.fallback_reason&&<p role="status">{f.fallback_reason}</p>}
 {!!f.reconstructed&&<p>Reduced confidence · {f.replayed.length} gap repairs and {f.seeded?.length??0} initialized inputs. Forecast values are unchanged.</p>}
 {d.hybrid&&<details><summary>Collection diagnostics</summary><SensorHealth d={d}/></details>}
 <ResponsiveContainer width="100%" height={300}><LineChart data={chart} margin={{right:36,top:20}}>
 <XAxis dataKey="t" type="number" domain={["dataMin","dataMax"]} tickFormatter={t=>fmtShort(new Date(t).toISOString())} minTickGap={62}/>
 <YAxis width={82} domain={([lo,hi]:[number,number])=>{const mid=(lo+hi)/2,span=Math.max(.10,(hi-lo)*.6);return [mid-span,mid+span]}} tickFormatter={n=>Number(n).toFixed(2)} unit=" m"/><Tooltip formatter={v=>Number(v).toFixed(5)+" m"} labelFormatter={t=>fmtTime(new Date(Number(t)).toISOString())}/>
 <ReferenceLine x={Date.parse(f.origin)} stroke="#0967ad" strokeDasharray="4 3" label={{value:"Origin",position:"insideBottomLeft"}}/>
 <ReferenceLine x={Math.max(now,Date.now())} ifOverflow="extendDomain" label="Now" stroke="#637888"/><ReferenceLine x={Date.parse(selected.time)} stroke="#c35a0a" strokeDasharray="3 4"/>
 <Line dataKey="level" name="Observation" stroke="#086ac0" strokeWidth={2.5} dot={false} isAnimationActive={false}/>
 {d.hybrid&&<Line dataKey="reconstructed" name="Reconstructed" stroke="#8497aa" strokeWidth={3} dot={false} isAnimationActive={false}/>}
 <Line dataKey="forecast" name={f.executed?"LSTM":"Baseline"} connectNulls stroke="#cf610a" strokeWidth={2.5} strokeDasharray="6 4" dot={false} activeDot={{r:5}} isAnimationActive={false}/>
 </LineChart></ResponsiveContainer>
 <small>Blue · {d.hybrid?"collected synthetic observations. Grey · reconstructed or initialized history":"measured observations"}. Orange · five target estimates joined for readability. {f.executed?"Point estimates only. Persistence holds the origin level constant.":"No LSTM output for this window."}</small>
 <div className="scroll"><table><thead><tr>{["Lead","Use","Target IST","Level m","Δ cm","Movement","Directional reliability","Historical MAE cm","Uncertainty","Persistence m"].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {f.rows.map(v=><tr key={v.hours} aria-selected={lead===v.hours}><td>+{v.hours}h {v.expired?"· elapsed":""}</td><td>{category(v.hours)}</td><td>{fmtShort(v.time)}</td><td>{v.level.toFixed(5)}</td><td>{v.change_cm.toFixed(3)}</td><td>{v.movement??"—"}</td>
 <td>{v.reliability&&v.trend!=="Direction uncertain"&&v.reliability.above_n>=30?fixed(v.reliability.above_pct,1)+"% agreement (n="+v.reliability.above_n+")":"Direction uncertain"}</td>
 <td>{f.executed?fixed(validation.metrics.find(m=>m.model==="LSTM"&&m.regime==="All"&&m.hours===v.hours)?.mae_cm):"—"}</td><td>Interval unavailable</td><td>{v.persistence.toFixed(3)}</td></tr>)}</tbody></table></div>
 <small>Movement shows the sign of the predicted change. Direction remains uncertain within the validation median absolute error or with fewer than 30 above-threshold examples. Agreement describes that validation subset under the rainfall masking scenario. It is not a probability for this reading. Historical MAE is not an interval.</small>
 <details><summary>Forecast diagnostics</summary>
 <p>Forecast ID · {f.id}</p>
 <p>Rainfall available · {Object.entries(f.rainfall??{}).map(([site,mask])=>site.replace("_"," ")+" "+mask.filter(Boolean).length+"/"+mask.length+" hours").join(" · ")||"Not applicable"}</p>
 <details><summary>Input observation identifiers</summary><EvidenceIds ids={f.input_ids??[]}/></details>
 <p>Model checkpoint loaded · {f.loaded?"Yes":"No"} · {f.checkpoint??"No checkpoint used"} · {f.model}</p>
 <p>Required observations · {f.required} · Available consecutive observations · {f.available} · Input tensor shape · {f.input_shape?"["+f.input_shape.join(", ")+"]":"—"}</p>
 <p>Inference executed · {f.executed?"Yes":"No"} · Forecast origin · {fmtTime(f.origin)} · Fallback reason · {f.fallback_reason??"None"}</p>
 <div className="scroll"><table><thead><tr><th>Input IST</th><th>Level m</th><th>Source</th></tr></thead><tbody>
 {f.inputs.map((level,i)=><tr key={i}><td>{fmtTime(f.timestamps[i])}</td><td>{level.toFixed(3)}</td><td>{f.replayed.includes(f.timestamps[i])?"Reconstructed synthetic reading":f.seeded?.includes(f.timestamps[i])?"Initialized synthetic reading":d.hybrid?"Synthetic sensor":"CWC"}</td></tr>)}</tbody></table></div>
 <p>Raw model output (cm) · {f.raw_cm?.map(v=>v.toFixed(7)).join(" · ")??"Unavailable"}</p>
 <p>Forecast output (m) · {f.rows.map(v=>v.level.toFixed(7)).join(" · ")}</p></details></section>
}

export function Controls({d,page,refresh}:{d:DashboardDoc;page:number;refresh:()=>void}) {
 const x=d.exercise!
 const [s,set]=useState(d.hybrid?Math.max(0,x.scenarios.indexOf(x.mode??"")):x.scenario)
 const [speed,pace]=useState(x.speed)
 const [busy,lock]=useState(false)
 const [error,warn]=useState("")
 const r=x.request
 async function act(action:string) {
   lock(true)
   warn("")
   try {
     const response=await fetch(d.hybrid?"/api/hybrid":"/api/exercise",{method:"POST",headers:{"Content-Type":"application/json"},
       body:JSON.stringify({action,mode:x.scenarios[s],scenario:s,speed,id:r?.id})})
     if(!response.ok) throw Error((await response.json()).error)
     refresh()
   } catch(e){warn(String(e))} finally {lock(false)}
 }
 const button=(a:string)=><button key={a} disabled={busy} onClick={()=>act(a)}>{a}</button>
 const f=x.forecast
 const chart=x.series.map(([time,level],i)=>({time,epoch:Date.parse(time),level,predicted:i===x.series.length-1 && f?level:null}))
 for(const row of f?.rows??[])chart.push({time:row.time,epoch:Date.parse(row.time),level:null,predicted:row.level})
 const event=x.timeline[x.timeline.length-1]
 return <>
 {!d.monitored&&<section className="box exercise">
 <div className="tools">
 <select aria-label="Scenario" value={s} onChange={e=>set(+e.target.value)}>{x.scenarios.map((v,i)=><option key={v} value={i}>{v}</option>)}</select>
 {d.hybrid?<><button disabled={busy} onClick={()=>act("Force")}>Apply next reading</button><b>{x.applied} · {x.mode!==x.applied?"Queued "+x.mode:"5 min · IST"}</b></>:<>
 <select aria-label="Speed" value={speed} onChange={e=>pace(+e.target.value)}><option value={5}>1 h / 5 s</option><option value={3600}>Normal speed</option></select>
 {["Start","Apply",x.running?"Pause":"Resume","Reset"].map(button)}
 </>}
 <a href={d.hybrid?"/api/hybrid.csv":"/api/exercise.csv"}>Session audit CSV</a>
 </div>
 {d.hybrid?<small>Synthetic history before {fmtTime(x.seed_until)} · prototype thresholds</small>:<small>Prototype thresholds only. Start creates a session. Apply changes inputs in this session. Reset starts paused. All decisions stay local.</small>}
 <p><b>{d.scenario} · {d.hybrid?fmtTime(x.sensor_ist):((x.running?"Running":"Paused")+" · hour "+x.hour)} · {event.state} {x.eligible?"":"· UNCERTAIN — human review required"}</b> · {event.risk} · {x.rate==null?"No current rate":(d.river?.trend?.direction??"Unknown")+" "+x.rate+" m/h"} · release forcing {x.release} m/h</p>
 {error&&<p role="alert">{error}</p>}
 {!d.control&&r&&<details open={r.status==="Pending"}><summary>Simulated approval · {r.status} · {fmtTime(r.time)}</summary>
 {r.detail} {r.status==="Pending"&&<>{button("Approve")} {button("Reject")}</>}
 <small>Evidence {r.evidence.join(" · ")}</small></details>}
 {[0,1].includes(page)&&<><div>{d.hybrid?"Research inputs":"Scenario"} · <Weather w={d.weather}/></div><div>Open-Meteo · real clock only · {x.actual?.current?.time?<Weather w={x.actual}/>:"Unavailable"}</div></>}
 {[0,3,4,6].includes(page)&&<div>Cross-check · {d.river?.cross_source_check?.status??"Unavailable"} · reverification {x.check} · {x.conflicts??"Unknown"} unresolved conflicts · {event.verified?"Research assessment eligible":"Permissions restricted"}</div>}
 </section>}
 {d.monitored&&!d.control&&r&&page===6&&<section className="box exercise">Local review · {r.status} {r.status==="Pending"&&<>{button("Approve")} {button("Reject")}</>}{error}</section>}
 {page===2&&!d.monitored&&<section className="box exercise"><h2>Synthetic sensor · {event.level??"Unavailable"} {event.level!=null?"m":""}</h2>
 <p>{f?f.model+" · origin "+fmtTime(f.origin):"Prediction withheld pending valid readings"}</p>
 <ResponsiveContainer width="100%" height={260}><LineChart data={chart} margin={{right:28}}>
 <XAxis dataKey="epoch" type="number" domain={["dataMin","dataMax"]} tickFormatter={t=>fmtShort(new Date(t).toISOString())} minTickGap={64}/>
 <YAxis domain={["auto","auto"]} width={64}/><Tooltip labelFormatter={(_,p)=>fmtTime(p[0]?.payload?.time)}/>
 <Line dataKey="level" stroke="#036c92" strokeWidth={2.5} dot={false} isAnimationActive={false}/>
 <Line dataKey="predicted" stroke="#ba5506" strokeWidth={2.5} strokeDasharray="6 4" isAnimationActive={false}/>
 </LineChart></ResponsiveContainer>
 <small>Solid blue · {d.hybrid?"five-minute":"hourly"} observations since {fmtTime(x.series[0][0])}. Dashed orange · advisory projections. Historical validation residual bands have no guaranteed simulation coverage.</small>
 {f&&<div className="scroll"><table><thead><tr>{["Lead","Target IST","Level","Trend","Persistence","Historical 5–95% band"].map(k=><th key={k}>{k}</th>)}</tr></thead>
 <tbody>{f.rows.map(v=><tr key={v.hours}><td>+{v.hours} h</td><td>{fmtShort(v.time)}</td><td>{v.level} m</td><td>{v.trend}</td><td>{v.persistence} m</td><td>{v.interval?.join(" – ")??"—"}</td></tr>)}</tbody></table></div>}
 </section>}
 {page===6&&!d.monitored&&<section className="box exercise"><h2>Research permissions · {event.state}</h2>
 <div className="scroll"><table><thead><tr>{["Agent","Capability","State","Decision","Trust","Evidence","Reason","Approval","Previous","Last change"].map(n=><th key={n}>{n}</th>)}</tr></thead>
 <tbody>{Object.entries(x.permissions).map(([name,v])=>{
 const parts=name.split(" · "),log=x.permissions_log?.[name],safe=/monitor$|collect evidence|reverify/.test(name)
 const traffic=name.startsWith("Traffic")||name.includes("evacuation")
 const real=name.startsWith("Real "),review=name==="Human review"
 return <tr key={name}><td>{parts.length>1?parts[0]:"Coordinator"}</td><td>{parts[parts.length-1]}</td><td>{event.state}</td><td><b>{v}</b></td>
 <td>{safe||real||review?"—":"Gauge & weather ≥ "+(x.min_trust??60)}</td><td>{safe?"Collection":real?"Never eligible":review?"Human review":traffic?"Weather, gauge, routes":"Weather & gauge"}</td>
 <td>{real?"Research only":v==="RESTRICT"?"Missing or conflicting evidence":review&&v!=="BLOCK"?"Human decision required":v==="BLOCK"?"State or route requirement unmet":"Permitted locally"}</td><td>{review||name.includes("proposal")||name.includes("evacuation")?"Human":"—"}</td><td>{log?.previous??"—"}</td><td>{fmtTime(log?.at)}</td></tr>})}</tbody></table></div></section>}
 {page===5&&<section className="box exercise"><h2>State transition history</h2>
 {!x.transitions.length&&"No changes since initialization"}
 {x.transitions.map(t=><details key={t.time}><summary>{fmtTime(t.time)} · {t.previous} → {t.state}</summary>{t.reason?.map(readable).join(" · ")}<EvidenceIds ids={t.evidence??[]}/></details>)}</section>}
 {[0,6,9].includes(page)&&<details className="box exercise" open={page===9}><summary>Event timeline · {event.risk} · trust {event.trust} · {event.changes.length} changes</summary>
 <div className="events">{[...x.timeline].reverse().map(t=><div key={t.time}><b>{fmtTime(t.time)} · {t.level??"Missing"} m · {t.verified?"Eligible":"Restricted"} · trust {t.trust} · {t.risk} · {t.state}</b><small>{t.changes.join(" / ")}</small></div>)}</div></details>}
 </>
}
