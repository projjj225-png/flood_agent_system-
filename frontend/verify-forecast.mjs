// Integration check against the running Vite proxy and real model.
import {createServer} from "vite";
import React from "react";
import {renderToStaticMarkup as render} from "react-dom/server";
import {writeFileSync} from "node:fs";
import assert from "node:assert/strict";
const server=await createServer({server:{middlewareMode:true,hmr:false},appType:"custom"});
try {
  const get=async path=>{
    const res=await fetch("http://127.0.0.1:5173/api/dashboard"+path);
    assert.equal(res.status,200);
    return res.json();
  };
  const {parseAnalysis,parseDashboard}=await server.ssrLoadModule("/src/api.ts");
  const {HistoricalResult}=await server.ssrLoadModule("/src/components/historical.tsx");
  const {AnalysisSections}=await server.ssrLoadModule("/src/components/analysis.tsx");
  const {Dashboard}=await server.ssrLoadModule("/src/App.tsx");
  const doc=await get("/analysis");
  let live=await get("?mode=real");
  for(let attempt=0;attempt<24 && live.error==="Waiting for verified provider response";attempt++){
    await new Promise(resolve=>setTimeout(resolve,5000));
    live=await get("?mode=real");
  }
  assert(parseAnalysis(doc).ok && parseDashboard(live).ok);
  const {Command}=await server.ssrLoadModule("/src/Command.tsx");
  const {fetchExercise}=await server.ssrLoadModule("/src/api.ts");
  const originalFetch=globalThis.fetch;
  globalThis.fetch=(path,...args)=>originalFetch(new URL(path,"http://127.0.0.1:5173"),...args);
  const current=await fetchExercise(new AbortController().signal);
  const {fetchMonitor}=await server.ssrLoadModule("/src/api.ts");
  const monitor=await fetchMonitor(new AbortController().signal);
  assert(monitor.ok,monitor.error);
  const hybrid=await fetchExercise(new AbortController().signal,"hybrid");
  globalThis.fetch=originalFetch;
  assert(hybrid.ok,hybrid.error);
  for(const data of [monitor.value,live,hybrid.value,current.value]){
    assert(data.snapshot_id.startsWith((data.monitored?"monitor":data.operating_mode)+"-"));
    for(const route of ["overview","agent-monitoring","river-forecasting","evidence-and-trust","risk-assessment","disaster-states","capability-control","historical-evaluation","model-performance","audit-logs"]){
      globalThis.location={hash:"#"+route};
      const html=render(React.createElement(Command,{doc:data,analysis:doc,demo:data.is_simulated,online:true,changeMode:()=>{},refresh:()=>{}}));
      if(data.monitored){
        assert(!html.includes('aria-label="Operating mode"')&&!html.includes('aria-label="Scenario"'));
        if(route==="capability-control") assert(html.includes("Decision support permissions")&&html.includes("Route verification")&&html.includes("Permission changes and revocations")&&html.includes("Human review requests"));
        if(route==="historical-evaluation")assert(html.includes("Observed and predicted levels")&&html.includes("Rising water"));
        if(route==="model-performance")assert(html.includes("Residual distribution")&&html.includes("Training and validation loss"));
        if(route==="risk-assessment"){
          const order=["Current flood risk","Future risk outlook","Contributing factors","Missing evidence","Recommended monitoring","Human review requests"].map(s=>html.indexOf(s));
          assert(order.every((p,i)=>p>=0&&(!i||p>order[i-1])));
          assert(!html.includes("Closed · Pending"));
        }
        if(route==="agent-monitoring"&&data.tomtom){
          const t=data.tomtom
          for(const field of ["TomTom road conditions","Traffic trust","Successful flow responses","Unique road segments","Duplicate segments","Last successful update"])assert(html.includes(field),field)
          if(t.status!=="UNAVAILABLE"){
            assert(html.includes("Speed reduction")&&html.includes("Verified route coverage"))
            for(const c of Object.values(t.coverage??{}))assert(html.includes(c.verified+"/"+c.total+" independent points"))
            if(t.segments.some(s=>s.duplicate_of))assert(html.includes("Shared with")&&html.includes("Shared flow"))
          }
        }
        if(route==="agent-monitoring")assert(html.includes("Last attempt IST")&&html.includes("Scheduler"));
        if(route==="evidence-and-trust")assert(html.includes("Verification matrix")&&html.includes("Independent corroboration"));
        if(route==="river-forecasting"&&data.primary){
          assert(["Input data quality","Directional reliability","Change from origin","Rolling forecast performance","Experimental outlook","Extended forecast","Short-term forecast","Interval unavailable","Historical CWC backtest"].every(s=>html.includes(s)));
          assert(html.includes("Forecast diagnostics")&&html.includes("Persistence m"));
          for(const point of data.primary.rows) assert(html.includes(point.level.toFixed(5)));
          if(data.primary.executed)assert(html.includes("LSTM_12.pt")&&html.includes("[1, 12, 9]"));
        }
      }
      assert(html.includes(data.snapshot_id),data.operating_mode+" snapshot "+route);
      assert(!/\bNaN\b|Invalid Date/.test(html.replaceAll("&#x27;NaN&#x27; is not a finite number","rejected nonfinite value")),data.operating_mode+" "+route+" "+html.match(/.{0,32}(?:\bNaN\b|Invalid Date).{0,32}/)?.[0]);
    }
  }
  console.log("Verified all ten unified pages and isolated compatibility routes");
  assert(current.ok,current.error);
  for (const route of ["overview","agent-monitoring","river-forecasting","evidence-and-trust","risk-assessment","disaster-states","capability-control","historical-evaluation","model-performance","audit-logs"]) {
    globalThis.location={hash:"#"+route};
    const page=render(React.createElement(Command,{doc:current.value,analysis:doc,demo:true,online:true,changeMode:()=>{},refresh:()=>{}}));
    assert(page.includes('aria-current="page"') && page.includes("Session audit CSV"),route);
    assert(!page.includes("NaN") && !page.includes("Invalid Date"),route);
    if(route==="capability-control") assert(page.includes("Research permissions"));
  }
  globalThis.location={hash:"#developer-testing"};
  const devHtml=render(React.createElement(Command,{doc:current.value,analysis:doc,demo:true,mode:"exercise",online:true,refresh:()=>{}}));
  assert(devHtml.includes("Run 14 isolated trials")&&devHtml.includes('aria-label="Scenario"'));
  delete globalThis.location;
  console.log("Rendered all ten exercise pages");
  const history=render(React.createElement(AnalysisSections,{doc}));
  assert(history.includes("Forecast origin (IST)") && history.includes("Upper Anicut LSTM"));
  const markup=render(React.createElement(Dashboard,{doc:live}));
  assert(!markup.includes("SIMULATED DATA"));
  const {eligible_origins:origins,horizons}=doc.forecast.evaluation;
  const proof={origins:origins.length,state:live.state.state_used_for_capability_checks,live:live.river.level,runs:[]};
  for(const origin of [origins[0],origins.at(-1)]) {
    const run=await get("/historical-forecast?origin="+encodeURIComponent(origin));
    assert.equal(run.origin,origin);
    assert.equal(run.predictions.length,5);
    const html=render(React.createElement(HistoricalResult,{run,horizons}));
    const model=render(React.createElement(HistoricalResult,{run,horizons,view:"model"}));
    assert(html.includes("Historical decision support") && model.includes("Training and validation loss"));
    assert.equal(run.decision_support.events.at(-1).time,origin);
    assert.equal(run.research.predictions.length,5);
    for(const p of run.research.predictions) {
      assert(html.includes(p.predicted_m.toFixed(4)) && html.includes(p.actual_m.toFixed(4)));
    }
    proof.runs.push({origin,observed:run.last_observed_level_m,renderedTable:html.match(/<table>.*?<\/table>/s)[0]});
  }
  writeFileSync("../outputs/rolling_frontend_evidence.json",JSON.stringify(proof,null,2));
  console.log("Verified live and historical React render, Vite proxy, both origins and ten predictions", origins.length);
} finally {await server.close();}
