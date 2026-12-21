import { Leads } from "../Trend";
import { useState, useEffect, useMemo } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { HorizonEvaluation } from "../types";
import { fmtTime } from "../format";

type Row = {
  time: string;
  horizon_hours: number;
  actual_m: number;
  predicted_m: number;
  error_m: number;
  trend: string;
};
type Score = {
  mae_m: number;
  rmse_m: number;
  r2: number | null;
  samples: number;
  coverage: number;
  rising: { samples: number; mae_m: number | null };
  high: { samples: number; mae_m: number | null };
};
type Event = {
  time: string;
  level_m: number;
  source: string;
  quality: string;
  verification: string;
  confidence: string;
  risk: string;
  condition: string;
  current: string;
  result: string;
  outcome: string;
  reason: string;
  decisions: { capability: string; allowed: boolean; reason: string }[];
};
type Run = {
  observations?: { time: string; level_m: number }[];
  research?: {
    model: string;
    epoch: number;
    history: number[][];
    metrics: Record<string, Record<string, Score>>;
    predictions: Row[];
    high: number;
    rolling_choice: string;
  };
  decision_support?: { events: Event[]; initialization: string };
  origin: string;
  last_observed_level_m: number;
  predictions: Row[];
};

export function HistoricalRun({
  origins,
  horizons,
  view = "history",
}: {
  view?: "model" | "history" | "forecast";
  origins: string[];
  horizons: HorizonEvaluation[];
}) {
  const [playing, play] = useState(false);
  const supplied = origins;
  origins = useMemo(
    () => [...supplied].sort((a, b) => Date.parse(a) - Date.parse(b)),
    [supplied],
  );
  const [choice, choose] = useState("");
  const origin = origins.includes(choice) ? choice : origins[0];
  const [run, setRun] = useState<Run>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!origin) return;
    const c = new AbortController();
    setError("");
    fetch(
      "/api/dashboard/historical-forecast?origin=" + encodeURIComponent(origin),
      { signal: c.signal },
    )
      .then(async (response) => {
        const r = await response.json();
        if (
          !response.ok ||
          r.scope !== "HISTORICAL_RESEARCH" ||
          r.origin !== origin ||
          r.predictions?.length !== 5 ||
          r.predictions.some(
            (p: Row) =>
              ![p.actual_m, p.predicted_m, p.error_m].every(Number.isFinite),
          )
        )
          throw Error(r.error || "Incomplete historical result");
        if (!c.signal.aborted) setRun(r);
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(String(e));
      });
    return () => c.abort();
  }, [origin]);
  const next = origins[origins.indexOf(origin) + 1];
  useEffect(() => {
    if (!playing || !next || error || run?.origin !== origin) return;
    const id = setTimeout(() => choose(next), 3000);
    return () => clearTimeout(id);
  }, [playing, next, error, run, origin]);
  if (!origin) return <p>No complete held-out forecast windows available.</p>;
  return (
    <article className="card">
      {view !== "model" && (
        <>
          <button
            disabled={!!error}
            onClick={() => {
              if (!next) choose(origins[0]);
              play(!playing || !next);
            }}
          >
            {!next ? "Restart" : playing ? "Pause" : "Play"}
          </button>{" "}
          <label>
            Forecast origin (IST){" "}
            <select value={origin} onChange={(e) => choose(e.target.value)}>
              {origins.map((t) => (
                <option key={t} value={t}>
                  {fmtTime(t).replace(/ IST$/, "")}
                </option>
              ))}
            </select>
          </label>
          <p>
            Historical research only. Each forecast uses measurements through
            the selected hour.{" "}
            {view === "history" && "Errors equal prediction minus observation."}
          </p>
        </>
      )}
      {error ||
        (run?.origin === origin ? (
          <HistoricalResult view={view} run={run} horizons={horizons} />
        ) : (
          "Running LSTM inference..."
        ))}
    </article>
  );
}

export function HistoricalResult({
  run,
  horizons,
  view = "history",
}: {
  view?: "model" | "history" | "forecast";
  run: Run;
  horizons: HorizonEvaluation[];
}) {
  const experiment = run.research;
  const rows = experiment?.predictions ?? run.predictions;
  const history = experiment?.history.map(([train, validation], i) => ({
    epoch: i + 1,
    train,
    validation,
  }));
  const replay = run.decision_support;
  const event = replay?.events[replay.events.length - 1];
  const missedCoverage =
    experiment &&
    Object.values(experiment.metrics).filter((m) => m.LSTM.coverage < 0.8)
      .length;
  if (view === "forecast")
    return experiment ? (
      <Leads
        points={run.observations ?? []}
        base={run.last_observed_level_m}
        origin={run.origin}
        forecasts={rows}
      />
    ) : (
      <p>Direct checkpoint unavailable</p>
    );
  return (
    <>
      <p>
        {experiment
          ? "Direct residual LSTM / 12 hours / " + experiment.model
          : "Original recursive LSTM / 12 hours"}
      </p>
      {view === "model" && experiment && (
        <p className="note">
          <strong>Operational eligibility &middot; research only.</strong>{" "}
          {missedCoverage} of 5 leads fall below 80% interval coverage.
          Evaluation reuses the inspected historical test period.
        </p>
      )}
      {view === "history" && (
        <>
          <h3>
            Observed at origin &middot; {run.last_observed_level_m.toFixed(3)} m
          </h3>
          <ResponsiveContainer width="100%" height={270}>
            <LineChart data={rows}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis
                type="number"
                dataKey="horizon_hours"
                ticks={[1, 3, 6, 12, 24]}
                domain={[0, 24]}
                unit="h"
              />
              <YAxis domain={["auto", "auto"]} unit=" m" width={90} />
              <Tooltip />
              <Legend />
              <Line
                dataKey="actual_m"
                name="Observed (m)"
                stroke="#2474ec"
                isAnimationActive={false}
              />
              <Line
                dataKey="predicted_m"
                name="LSTM (m)"
                stroke="#e87919"
                strokeDasharray="5 3"
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </>
      )}
      <div style={{ overflowX: "auto" }}>
        <table>
          <thead>
            <tr>
              {(view === "history"
                ? [
                    "Lead",
                    "LSTM (m)",
                    "Actual (m)",
                    "Error (m)",
                    "Forecast trend",
                  ]
                : [
                    "Lead",
                    "Test N",
                    "MAE (m)",
                    "RMSE (m)",
                    "R²",
                    "Persistence MAE (m)",
                  ]
              ).map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => {
              const models = horizons.find(
                (h) => h.horizon_hours === p.horizon_hours,
              )?.models;
              const m =
                experiment?.metrics[p.horizon_hours]?.LSTM ??
                models?.lstm?.test;
              return (
                <tr key={p.horizon_hours}>
                  <td>
                    +{p.horizon_hours}h
                    {view === "history" && (
                      <>
                        <br />
                        {fmtTime(p.time)}
                      </>
                    )}
                  </td>
                  {view === "history" ? (
                    <>
                      {[p.predicted_m, p.actual_m, p.error_m].map((v, i) => (
                        <td key={i}>{v.toFixed(4)}</td>
                      ))}
                      <td>{p.trend}</td>
                    </>
                  ) : (
                    <>
                      <td>{m?.samples}</td>
                      {[
                        m?.mae_m,
                        m?.rmse_m,
                        m?.r2,
                        models?.persistence?.test?.mae_m,
                      ].map((v, i) => (
                        <td key={i}>{v?.toFixed(4) ?? "n/a"}</td>
                      ))}
                    </>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {view === "model" && (
        <>
          <p className="small">
            Metrics cover all eligible test pairs at each lead. Persistence
            holds the origin level constant.
          </p>
          {experiment && (
            <>
              <h3>Matched test performance</h3>
              {horizons.some((h) => {
                const v = h.models?.lstm?.test?.mae_m;
                return (
                  v != null &&
                  Math.abs(
                    (experiment.metrics[h.horizon_hours]?.original?.mae_m ??
                      v) - v,
                  ) > Math.max(1e-12, Math.abs(v) * 1e-6)
                );
              }) && (
                <p className="alert">
                  Original LSTM MAE differs between saved evaluation reports.
                  The matched comparison needs review.
                </p>
              )}
              <p>
                MAE in metres, using identical origins within each lead. Rolling
                validation favored {experiment.rolling_choice} for this
                lookback. The direct LSTM remains experimental.
              </p>
              <div style={{ overflowX: "auto" }}>
                <table>
                  <thead>
                    <tr>
                      {[
                        "Lead",
                        "Original",
                        "Direct LSTM",
                        "GRU",
                        "Ridge",
                        "Persistence",
                        "Interval coverage",
                        "Rising MAE (n)",
                        "High MAE (n)",
                      ].map((x) => (
                        <th key={x}>{x}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(experiment.metrics).map(([h, m]) => (
                      <tr key={h}>
                        <td>+{h}h</td>
                        {[
                          "original",
                          "LSTM",
                          "GRU",
                          "Ridge",
                          "persistence",
                        ].map((k) => (
                          <td key={k}>{m[k].mae_m.toFixed(4)}</td>
                        ))}
                        <td>{(100 * m.LSTM.coverage).toFixed(1)}%</td>
                        {[m.LSTM.rising, m.LSTM.high].map((v, i) => (
                          <td key={i}>
                            {v.mae_m?.toFixed(4) ?? "n/a"} ({v.samples})
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="small">
                Rising means a positive last hourly change. High means at or
                above the training 90th percentile ({experiment.high} m), a
                research grouping only. The coverage requirement is 80%.
              </p>
              <h3>Training and validation loss</h3>
              <p>
                Direct LSTM &middot; smooth L1 on changes in centimetres
                &middot; epoch {experiment.epoch} &middot; training{" "}
                {experiment.history[experiment.epoch - 1][0].toFixed(4)}{" "}
                &middot; validation{" "}
                {experiment.history[experiment.epoch - 1][1].toFixed(4)}
              </p>
              <ResponsiveContainer width="100%" height={220}>
                <LineChart data={history}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="epoch" />
                  <YAxis domain={["auto", "auto"]} />
                  <Tooltip />
                  <Legend />
                  <Line dataKey="train" stroke="#007969" dot={false} />
                  <Line dataKey="validation" stroke="#245bd4" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </>
          )}
        </>
      )}
      {view === "history" && replay && event && (
        <section className="info-box">
          <h3>Historical decision support</h3>
          <p>
            {fmtTime(event.time)} &middot; {event.source} &middot; QC{" "}
            {event.quality} &middot; Evidence {event.verification} &middot;
            Confidence {event.confidence}
          </p>
          <p>
            <strong>Risk assessment {event.risk}</strong> &middot;{" "}
            {event.reason}
          </p>
          <p>
            {replay.initialization} No configured gauge warning levels or
            independent confirmation. No live state changes or actions.
          </p>
          <p>
            Forecast only &middot; +24h {rows[4].trend}. The risk and state
            rules use measured evidence alone.
          </p>
          <details>
            <summary>Hourly evidence and state decisions</summary>
            <div style={{ overflowX: "auto" }}>
              <table>
                <thead>
                  <tr>
                    {[
                      "Time",
                      "Level (m)",
                      "Risk",
                      "Condition",
                      "Policy state",
                      "Decision",
                    ].map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {replay.events.map((e) => (
                    <tr key={e.time}>
                      <td>{fmtTime(e.time)}</td>
                      <td>{e.level_m}</td>
                      <td>{e.risk}</td>
                      <td>{e.condition}</td>
                      <td>
                        {e.outcome === "INSUFFICIENT_EVIDENCE"
                          ? "UNVERIFIED"
                          : e.current === e.result
                            ? e.current
                            : e.current + " to " + e.result}
                      </td>
                      <td>{e.outcome}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
          <h4>Capability checks under {event.current} policy</h4>
          <ul>
            {event.decisions.map((d) => (
              <li key={d.capability}>
                {d.capability.replace(/_/g, " ")} &middot;{" "}
                {d.allowed ? "Allowed in replay" : "Denied"} &middot; {d.reason}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
