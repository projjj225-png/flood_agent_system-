import {useEffect,useRef,useState} from "react"
import type {Map as LeafletMap, CircleMarker} from "leaflet"
import "leaflet/dist/leaflet.css"
import {fmtTime} from "./format"
import type {DashboardDoc} from "./types"

type Point=[number,number]
type Segment={
 flow_response?:boolean;observed_at?:string;openlr?:string
 id:string;name:string;requested_point:{latitude:number;longitude:number}
 condition:string;usable_flow:boolean;duplicate_of?:string;geometry:Point[]
 current_speed_kmph:number|null;free_flow_speed_kmph:number|null
 current_travel_time_s:number|null;free_flow_travel_time_s:number|null
 road_closure:boolean|null;confidence:number|null;reason:string|null
 returned_road?:{match_distance_m:number};incident_hold?:boolean
}
export type TomTomFeed={
 coverage?:Record<string,{verified:number;total:number;min_confidence:number|null}>
 provider_status:string;retrieved_at:string;usable:number;segments:Segment[]
 status:string;routes:Record<string,string>;reserved_24h?:number;budget_24h?:number
 incidents:{status:string;items:{label:string;description:string;location:Point;near:string[];category:number;roads:string[]}[]}
}
const point=(s:Segment):Point=>[s.requested_point.latitude,s.requested_point.longitude]
const colors:Record<string,string>={FREE_FLOW:"#087960",MODERATE:"#bf6500",HEAVY:"#b43e16",SEVERE:"#ab1b42",CLOSED:"#8d1230"}
const words=(s:string)=>s.replace(/_/g," ").toLowerCase()
const time=(v:number|null)=>v==null?"—":Math.floor(v/60)+"m "+Math.round(v%60)+"s"
function label(s:Segment){
 return s.duplicate_of?"Shared flow":s.usable_flow?words(s.condition):"Unverified"
}
function RoadMap({feed}:{feed:TomTomFeed}){
 const element=useRef<HTMLDivElement>(null)
 const map=useRef<LeafletMap|null>(null)
 const markers=useRef<CircleMarker[]>([])
 const [warning,warn]=useState("")
 const [selected,select]=useState(-1)
 const fresh=feed.status!=="UNAVAILABLE"
 const stamp=feed.retrieved_at
 useEffect(()=>{
  let disposed=false
  let observer:ResizeObserver|undefined
  import("leaflet").then(L=>{
   if(disposed||!element.current)return
   const m=L.map(element.current,{scrollWheelZoom:false})
   map.current=m
   const bounds=L.latLngBounds(feed.segments.map(point))
   m.fitBounds(bounds,{padding:[28,28],maxZoom:14})
   L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{
    maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · Traffic © TomTom'
   }).on("tileerror",()=>warn("Base map unavailable. Road markers and the table remain available.")).addTo(m)
   const text=(s:string)=>{const el=document.createElement("span");el.textContent=s;return el}
   for(const [i,s] of feed.segments.entries()){
    const color=fresh&&s.usable_flow?colors[s.condition]??"#566477":"#566477"
    if(s.geometry?.length&&!s.duplicate_of)L.polyline(s.geometry,{color,weight:4,opacity:.75}).addTo(m).bindTooltip(text(s.name))
    const marker=L.circleMarker(point(s),{radius:9,color:"white",weight:2,fillColor:color,fillOpacity:1})
      .addTo(m).bindPopup(text(s.name+" · "+(fresh?label(s):"Unavailable")+" · "+(fresh&&s.current_speed_kmph!=null?s.current_speed_kmph+" km/h":"No current speed")))
    marker.on("click",()=>select(i))
    markers.current.push(marker)
   }
   for(const item of feed.incidents.items){
    L.circleMarker(item.location,{radius:6,weight:2,color:"#77245d",fillColor:"#fbc8e8",fillOpacity:1})
     .bindPopup(text([item.label,item.description,item.roads.join(", ")].filter(Boolean).join(" · "))).addTo(m)
   }
   observer=new ResizeObserver(()=>m.invalidateSize())
   observer.observe(element.current)
  }).catch(()=>warn("Interactive map unavailable. Use the segment table below."))
  return ()=>{disposed=true;observer?.disconnect();map.current?.remove();map.current=null;markers.current=[]}
 },[stamp,fresh])
 return <>
 <div className="tools"><button onClick={()=>{map.current?.fitBounds(feed.segments.map(point),{padding:[28,28]});select(-1)}}>Show all roads</button>
 <small>Green · free flow　Amber · moderate　Red · heavy or closed　Grey · shared or uncertain　Purple · area incident</small></div>
 <div ref={element} className="tomtom-map" aria-label="Interactive road conditions around Upper Anicut and Tiruchirappalli"/>
 {warning&&<p role="status">{warning}</p>}
 <div className="scroll"><table><thead><tr>{["Road · select to locate","Current / free km/h","Speed reduction","Current / free travel","Congestion","Flow closure","Match","Evidence quality","Updated"].map(k=><th key={k}>{k}</th>)}</tr></thead>
 <tbody>{feed.segments.map((s,i)=><tr key={s.id} aria-selected={selected===i}>
 <td><button className="road-link" onClick={()=>{map.current?.setView(point(s),15);markers.current[i]?.openPopup();select(i)}}>{s.name}</button>
 {s.duplicate_of?<small>Shared with {feed.segments.find(v=>v.id===s.duplicate_of)?.name}</small>:s.reason&&<small>{s.reason}</small>}<details><summary>Road match</summary><small>{point(s).join(", ")} · {s.geometry?.length??0} geometry points</small><small>OpenLR · {s.openlr??"Unavailable"}</small></details></td>
 <td>{s.current_speed_kmph??"—"} / {s.free_flow_speed_kmph??"—"}</td>
 <td>{s.current_speed_kmph!=null&&s.free_flow_speed_kmph?Math.max(0,100*(1-s.current_speed_kmph/s.free_flow_speed_kmph)).toFixed(1)+"%":"—"}</td>
 <td>{time(s.current_travel_time_s)} / {time(s.free_flow_travel_time_s)}</td>
 <td>{label(s)}</td><td>{s.road_closure==null?"Unknown":s.road_closure?"Reported closed":"None reported"}{s.incident_hold&&" · check nearby incident"}</td>
 <td>{s.returned_road?s.returned_road.match_distance_m+" m":"—"}</td><td>{s.confidence==null?"—":Math.round(s.confidence*100)+"%"}<small>{s.duplicate_of?"Duplicate":s.incident_hold?"Incident review":s.usable_flow?"Matched":"Unverified"}</small></td>
 <td>{s.observed_at?fmtTime(s.observed_at):"—"}</td>
 </tr>)}</tbody></table></div>
 <small>Speeds and times describe the provider’s matched stretch. A nearby incident does not establish a closure on that road. Traffic flow cannot establish flood safety.</small>
 <details><summary>Area incidents · {feed.incidents.status==="OK"?feed.incidents.items.length:feed.incidents.status}</summary>
 {feed.incidents.items.map((item,i)=><p key={i}><button onClick={()=>map.current?.setView(item.location,16)}>{item.label}</button> {item.description} {item.roads.join(", ")} · {item.near.length?"Within 100 m of "+item.near.map(words).join(", "):"Outside monitored points"}</p>)}</details>
 </>
}

export function TrafficMap({d}:{d:DashboardDoc}){
 const feed=d.tomtom
 if(!feed)return null
 const responses=feed.segments.filter(s=>s.flow_response??!!s.returned_road)
 const duplicates=responses.filter(s=>s.duplicate_of)
 const unique=responses.filter(s=>s.returned_road&&!s.duplicate_of)
 return <section id="traffic-monitoring" className="box exercise research">
 <h2>Traffic Monitoring · TomTom road conditions</h2>
 <div className="riskMetrics">
 <div>Successful flow responses<strong>{responses.length} / 7</strong></div>
 <div>Unique road segments<strong>{unique.length}</strong></div>
 <div>Duplicate segments<strong>{duplicates.length}</strong></div>
 <div>Last successful update<strong>{fmtTime(d.health?.Traffic?.success)}</strong></div></div>
 <div className="riskMetrics"><div>Usable distinct flows<strong>{feed.usable} / {feed.segments.length||7}</strong></div>
 <div>Traffic trust<strong>{d.control?.scores.traffic?.current??"—"} / 100</strong></div>
 <div>Area incidents<strong>{feed.incidents.status==="OK"?feed.incidents.items.length:"Unavailable"}</strong></div>
 <div>Route assessment<strong>{words(feed.status)}</strong></div></div>
 <p>{feed.provider_status} · Batch retrieved {fmtTime(feed.retrieved_at)} · Next refresh {fmtTime(d.health?.Traffic?.next)}</p>
 {feed.status==="UNAVAILABLE"?<p>Current road conditions unavailable. Route decisions are restricted.</p>:<>
 <h3>Verified route coverage</h3>
 {Object.entries(feed.routes).map(([k,v])=>{
 const c=feed.coverage?.[k]
 return <p key={k}><b>{words(k)} · {words(v)}</b> {c&&<> · {c.verified}/{c.total} independent points · {c.min_confidence==null?"Insufficient evidence":Math.round(100*c.min_confidence)+"% minimum provider confidence"}</>}</p>
 })}
 <small>Coverage counts configured points with usable evidence. It does not measure the percentage of road length or establish passability.</small>
 <RoadMap feed={feed}/></>}
 <small>Flow Segment Data and Incident Details · {feed.reserved_24h??0} requests reserved in 24 h · local limit {feed.budget_24h??"—"}</small>
 </section>
}
