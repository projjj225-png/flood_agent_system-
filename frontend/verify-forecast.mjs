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
  const doc=await get("/analysis"), live=await get("?mode=real");
  assert(parseAnalysis(doc).ok && parseDashboard(live).ok);
  const history=render(React.createElement(AnalysisSections,{doc}));
  assert(history.includes("Forecast origin (IST)") && history.includes("Upper Anicut LSTM"));
  const monitor=render(React.createElement(Dashboard,{doc:live}));
  assert(!monitor.includes("SIMULATED DATA"));
  const {eligible_origins:origins,horizons}=doc.forecast.evaluation;
  const proof={origins:origins.length,state:live.state.display_state,live:live.river.level,runs:[]};
  for(const origin of [origins[0],origins.at(-1)]) {
    const run=await get("/historical-forecast?origin="+encodeURIComponent(origin));
    assert.equal(run.origin,origin);
    assert.equal(run.predictions.length,5);
    const html=render(React.createElement(HistoricalResult,{run,horizons}));
    assert(html.includes("Historical decision support") && html.includes("Training and validation loss"));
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
