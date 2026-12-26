import { useState, useEffect } from "react";
import {
  CloudRain,
  CalendarClock,
  Clock3,
  TrendingUp,
  TrendingDown,
  MoveRight,
} from "lucide-react";
import {
  ResponsiveContainer,
  ComposedChart,
  Line,
  CartesianGrid,
  XAxis,
  YAxis,
  ReferenceLine,
  Tooltip,
  ReferenceDot,
} from "recharts";
import { fmtTime, fmtHour } from "./format";
type Point = {
  hours: number;
  time: string;
  predicted_m: number;
  change_cm: number;
  trend: string;
  interval?: number[];
  samples?: number;
  years?: number;
  window_days?: number;
};
type Score = {
  samples: number;
  mae_m: number;
  rmse_m: number;
  r2: number | null;
  coverage: number;
  half_width_m: number;
};
export type Result = {
  scope: string;
  authorizes_actions: boolean;
  affects_risk_assessment: boolean;
  operational: boolean;
  measured: boolean;
  status: string;
  method: "WEATHER_LSTM" | "SEASONAL_MEDIAN";
  generated_at: string;
  weather_through?: string;
  origin: string;
  validation: string;
  diagnostics: string[];
  predictions: Point[];
  recent: Point[];
  horizons: {
    hours: number;
    models: Record<string, { test: Score; validation: Score }>;
  }[];
};
const leads = [1, 3, 6, 12, 24];
const avg = (r: Result, key: string, split: "test" | "validation") =>
  (
    r.horizons.reduce((sum, h) => sum + h.models[key][split].mae_m, 0) /
    r.horizons.length
  ).toFixed(3);
function validate(d: Result) {
  if (
    d.scope !== "WEATHER_RESEARCH" ||
    d.authorizes_actions !== false ||
    d.measured !== false ||
    d.affects_risk_assessment !== false ||
    d.operational !== false
  )
    throw Error("Unexpected response scope");
  if (
    d.status !== "ESTIMATED" ||
    !["WEATHER_LSTM", "SEASONAL_MEDIAN"].includes(d.method)
  )
    throw Error(d.diagnostics?.join(" · ") || "No method available");
  const start = Date.parse(d.origin);
  if (
    !Number.isFinite(start) ||
    d.predictions.length !== 6 ||
    d.predictions.some((p, i) => p.hours !== [0, ...leads][i]) ||
    [...d.recent, ...d.predictions].some(
      (p) =>
        !Number.isFinite(p.predicted_m) ||
        Date.parse(p.time) !== start + p.hours * 3600000,
    )
  )
    throw Error("Incomplete forecast series");
  return d;
}
function Plot({ d, h, now }: { d: Result; h: number; now: number }) {
  const start = Date.parse(d.origin);
  const rows = [...d.recent, ...d.predictions.filter((p) => p.hours <= h)].map(
    (p) => ({
      t: Date.parse(p.time),
      past: p.hours <= 0 ? p.predicted_m : null,
      future: p.hours >= 0 ? p.predicted_m : null,
    }),
  );
  return (
    <>
      <div className="forecast-key">
        <span>Recent estimates</span>
        <span>Forecast</span>
        <span>IST · metres</span>
      </div>
      <ResponsiveContainer width="100%" height={290}>
        <ComposedChart
          data={rows}
          margin={{ top: 26, right: 32, bottom: 10, left: 0 }}
        >
          <CartesianGrid
            vertical={false}
            stroke="#dce5ef"
            strokeDasharray="4 4"
          />
          <XAxis
            type="number"
            dataKey="t"
            domain={["dataMin", "dataMax"]}
            ticks={rows
              .filter((_, i) => i % 3 === 0 || i === rows.length - 1)
              .map((r) => r.t)}
            tickFormatter={(v) => fmtHour(new Date(v).toISOString())}
            tickLine={false}
            axisLine={false}
            minTickGap={22}
            dy={8}
          />
          <YAxis
            width={65}
            domain={[(v: number) => v - 0.003, (v: number) => v + 0.003]}
            tickFormatter={(v) => v.toFixed(3)}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            labelFormatter={(v) => fmtTime(new Date(Number(v)).toISOString())}
            formatter={(v) => Number(v).toFixed(3) + " m"}
            contentStyle={{ borderRadius: 10 }}
          />
          <ReferenceLine
            x={now}
            stroke="#596d85"
            strokeDasharray="4 4"
            label={{ value: "Now", position: "top", fill: "#44566b" }}
          />
          <Line
            dataKey="past"
            name="Estimated"
            stroke="#246be6"
            strokeWidth={3}
            dot={{ r: 3, fill: "#fff" }}
            isAnimationActive={false}
          />
          <Line
            dataKey="future"
            name="Forecast"
            stroke="#e77b18"
            strokeWidth={3}
            strokeDasharray="7 5"
            dot={{ r: 4, fill: "#fff" }}
            isAnimationActive={false}
          />
          <ReferenceDot
            x={start}
            y={d.predictions[0].predicted_m}
            r={5}
            fill="#246be6"
            stroke="white"
            strokeWidth={2}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </>
  );
}
export function WeatherEstimate({ revision = 0, snapshot }: { revision?: number; snapshot?:Result|null }) {
  const [result, set] = useState<Result>();
  const [error, fail] = useState("");
  const [h, pick] = useState(6);
  const [split, choose] = useState<"test" | "validation">("test");
  const [retry, again] = useState(0);
  const [now, tick] = useState(Date.now);
  useEffect(() => {
    const c = new AbortController();
    let busy = false;
    async function load() {
      if (snapshot!==undefined) {
        try { if(snapshot) {set(validate(snapshot));fail("")} else set(undefined) }
        catch(e){set(undefined);fail(String(e))}
        return
      }
      if (busy) return;
      busy = true;
      try {
        const res = await fetch("/api/dashboard/weather-level", {
          signal: c.signal,
          cache: "no-store",
        });
        if (!res.ok) throw Error("Weather endpoint · HTTP " + res.status);
        const data = validate(await res.json());
        if (!c.signal.aborted) {
          set(data);
          tick(Date.now());
          fail("");
        }
      } catch (e) {
        if (!c.signal.aborted) fail(String(e));
      } finally {
        busy = false;
      }
    }
    const initial = setTimeout(load, 0);
    const id = setInterval(load, 60000);
    const boundary = setTimeout(load, 3600000 - (Date.now() % 3600000) + 1000);
    const clock = setInterval(() => tick(Date.now()), 10000);
    return () => {
      c.abort();
      clearTimeout(initial);
      clearTimeout(boundary);
      clearInterval(id);
      clearInterval(clock);
    };
  }, [retry, revision,snapshot]);
  const d = result;
  if (!d || now - Date.parse(d.origin) >= 3600000 || now < Date.parse(d.origin))
    return (
      <section className="box">
        <h2>River level estimate</h2>
        {error ? (
          <>
            <p>
              Estimate unavailable.{" "}
              <button onClick={() => again(retry + 1)}>Retry</button>
            </p>
            <details>
              <summary>Diagnostics</summary>
              {error}
            </details>
          </>
        ) : (
          <p className="loading">Updating the hourly estimate…</p>
        )}
      </section>
    );
  const seasonal = d.method === "SEASONAL_MEDIAN";
  const base = d.predictions[0],
    row = d.predictions.find((p) => p.hours === h)!;
  const Direction =
    row.trend === "Rising"
      ? TrendingUp
      : row.trend === "Falling"
        ? TrendingDown
        : MoveRight;
  return (
    <section className="box estimate" aria-label="Experimental river forecast">
      <div className="flex">
        <h2>
          {seasonal ? <CalendarClock /> : <CloudRain />}{" "}
          {seasonal
            ? "Seasonal river level estimate"
            : "Weather-Based River Level Estimate"}
        </h2>
        <span className="tag">
          {seasonal ? "Seasonal Baseline" : "Model Estimate"}
        </span>
      </div>
      <div className="flex">
        <small>
          {seasonal
            ? "Historical CWC median"
            : "Weather LSTM · Upper Anicut and Musiri"}{" "}
          · {d.validation} · Experimental research only
        </small>
        <small>
          <Clock3 size={14} /> {fmtTime(new Date(now).toISOString())}
        </small>
      </div>
      <div className="estimate-cards">
        <div>
          Estimated River Level<strong>{base.predicted_m.toFixed(3)} m</strong>
          <small>{fmtTime(base.time)}</small>
        </div>
        <div>
          Forecasted River Level<strong>{row.predicted_m.toFixed(3)} m</strong>
          <small>{fmtTime(row.time)}</small>
        </div>
        <div>
          Expected Change
          <strong>
            {row.change_cm > 0 ? "+" : ""}
            {row.change_cm.toFixed(2)} cm
          </strong>
          <small>From hourly estimate</small>
        </div>
        <div>
          Trend
          <strong>
            <Direction /> {row.trend}
          </strong>
          <small>
            Next {h} {h === 1 ? "hour" : "hours"}
          </small>
        </div>
      </div>
      <div className="flex">
        <b>River level outlook</b>
        <div className="tabs" aria-label="Forecast horizon">
          {leads.map((n) => (
            <button key={n} onClick={() => pick(n)} aria-pressed={h === n}>
              {n}h
            </button>
          ))}
        </div>
      </div>
      <Plot d={d} h={h} now={now} />
      <div className="flex">
        <small>
          Generated {fmtTime(d.generated_at)} · Refreshes automatically
        </small>
        <small>
          {seasonal
            ? row.samples + " CWC readings across " + row.years + " years"
            : "90% interval at +" +
              h +
              "h · " +
              row.interval?.map((v) => v.toFixed(3)).join(" – ") +
              " m"}
        </small>
      </div>
      <p>
        Calculated estimates only. Excluded from warnings and emergency
        decisions.
      </p>
      <details>
        <summary>
          Diagnostics and model validation {error && "· Refresh failed"}
        </summary>
        {error && <p>{error}</p>}
        {d.diagnostics.map((x) => (
          <p key={x}>{x}</p>
        ))}
        <p>
          {seasonal
            ? "Same-hour CWC median within ±" +
              row.window_days +
              " calendar days for the selected forecast."
            : "Open-Meteo weather through " +
              fmtTime(d.weather_through) +
              ". Recent points are recalculated from past weather."}{" "}
          Stable means within 0.1 cm.
        </p>
        {d.horizons?.length === 6 && (
          <>
            <p>
              Weather LSTM ·{" "}
              {d.validation === "INSUFFICIENT_SKILL"
                ? "Insufficient skill"
                : "Experimental"}{" "}
              · Operational use disabled. Trained on 2021–2023 CWC data. Nominal
              90% intervals use 2024 absolute errors. Seasonal patterns account
              for much of the predictive skill.
            </p>
            <div className="tabs">
              <button
                aria-pressed={split === "validation"}
                onClick={() => choose("validation")}
              >
                2024 validation
              </button>
              <button
                aria-pressed={split === "test"}
                onClick={() => choose("test")}
              >
                2025 test
              </button>
            </div>
            <p>
              Mean MAE across leads (m) · LSTM {avg(d, "lstm", split)} · Month
              median {avg(d, "month_median", split)} · Weather ridge{" "}
              {avg(d, "weather_ridge", split)} · LSTM with weather held at
              training means {avg(d, "calendar_only_ablation", split)}
            </p>
            <table>
              <thead>
                <tr>
                  {[
                    "Lead",
                    "Samples",
                    "MAE (m)",
                    "RMSE (m)",
                    "R²",
                    "Coverage",
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.horizons.map((h) => {
                  const m = h.models.lstm[split];
                  return (
                    <tr key={h.hours}>
                      <td>{h.hours}h</td>
                      <td>{m.samples}</td>
                      <td>{m.mae_m.toFixed(3)}</td>
                      <td>{m.rmse_m.toFixed(3)}</td>
                      <td>{m.r2?.toFixed(3) ?? "—"}</td>
                      <td>{(m.coverage * 100).toFixed(2)}%</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </>
        )}
      </details>
    </section>
  );
}
