import {
  Area,
  Bar,
  Brush,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fmtHour, fmtTime } from "./format";
import { useId, useState } from "react";
export type Sample = {
  time: string;
  level_m?: number | null;
  predicted_m?: number | null;
  interval?: number[] | null;
  rain?: number | null;
  chance?: number | null;
};
export function Trend({
  points,
  rain = false,
  zoom = false,
}: {
  points: Sample[];
  rain?: boolean;
  zoom?: boolean;
}) {
  const fillId = useId();
  const data = points
    .map((p) => ({ ...p, t: Date.parse(p.time) }))
    .filter((p) => Number.isFinite(p.t))
    .sort((a, b) => a.t - b.t);
  if (
    !data.some((p) =>
      rain ? p.rain != null : p.level_m != null || p.predicted_m != null,
    )
  )
    return <p className="empty">No usable readings available</p>;
  return (
    <ResponsiveContainer width="100%" height={zoom ? 310 : 213}>
      <ComposedChart
        data={data}
        margin={{ top: 14, right: 23, left: 0, bottom: 3 }}
      >
        <defs>
          <linearGradient id={fillId} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#237af5" stopOpacity=".2" />
            <stop offset="1" stopColor="#237af5" stopOpacity=".01" />
          </linearGradient>
        </defs>
        <CartesianGrid
          vertical={false}
          stroke="#e2eaf1"
          strokeDasharray="4 4"
        />
        <XAxis
          ticks={rain ? undefined : data.map((p) => p.t)}
          dataKey="t"
          type={rain ? "category" : "number"}
          domain={["dataMin", "dataMax"]}
          tickFormatter={(v) => fmtHour(new Date(v).toISOString())}
          axisLine={false}
          tickLine={false}
          minTickGap={20}
          dy={7}
        />
        <YAxis
          width={rain ? 36 : 62}
          domain={rain ? [0, "auto"] : ["auto", "auto"]}
          tickLine={false}
          axisLine={false}
          tickFormatter={(v) => String(+v.toFixed(4))}
        />
        <Tooltip
          formatter={(value) => Array.isArray(value) ? value.map(n=>Number(n).toFixed(3)).join(" – ") : typeof value === "number" ? Number(value.toFixed(3)) : value}
          labelFormatter={(v) => fmtTime(new Date(Number(v)).toISOString())}
          contentStyle={{ borderRadius: 10 }}
        />
        {rain ? (
          <>
            <YAxis
              yAxisId="chance"
              orientation="right"
              width={39}
              domain={[0, 100]}
              unit="%"
              tickLine={false}
              axisLine={false}
            />
            <Line
              yAxisId="chance"
              dataKey="chance"
              name="Precipitation chance (%)"
              stroke="#0b998e"
              strokeWidth={2}
              dot={{ r: 2 }}
              isAnimationActive={false}
            />
            <Bar
              dataKey="rain"
              name="Rain (mm)"
              fill="#0aa69e"
              radius={[4, 4, 0, 0]}
              maxBarSize={23}
              isAnimationActive={false}
            />
          </>
        ) : (
          <>
            <Area
              dataKey="level_m"
              name="Measured (m)"
              fill={"url(#" + fillId + ")"}
              stroke="#2474ec"
              strokeWidth={3}
              dot={{ r: 3, fill: "white", strokeWidth: 2 }}
              baseValue="dataMin"
              isAnimationActive={false}
            />
            <Area
              dataKey="interval"
              name="Interval (m)"
              stroke="none"
              fill="#ffb458"
              isAnimationActive={false}
            />
            <Line
              dataKey="predicted_m"
              name="LSTM (m)"
              stroke="#e87919"
              strokeDasharray="6 4"
              strokeWidth={3}
              isAnimationActive={false}
            />
          </>
        )}
        {zoom && data.length > 1 && (
          <Brush
            dataKey="t"
            height={24}
            stroke="#6994bc"
            tickFormatter={(v) => fmtHour(new Date(v).toISOString())}
          />
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
export function Leads({
  points,
  base,
  origin,
  forecasts,
}: {
  points: Sample[];
  base?: number | null;
  origin?: string | null;
  forecasts: (Sample & { horizon_hours: number; reason?: string | null })[];
}) {
  const [h, set] = useState(12);
  const row = forecasts.find((p) => p.horizon_hours === h);
  const delta =
    row?.predicted_m != null && base != null
      ? 100 * (row.predicted_m - base)
      : null;
  return (
    <>
      <div className="flex">
        <span>Origin · {fmtTime(origin)}</span>
        <div className="tabs">
          {[1, 3, 6, 12, 24].map((n) => (
            <button key={n} aria-pressed={n === h} onClick={() => set(n)}>
              {n}h
            </button>
          ))}
        </div>
      </div>
      <p>
        <b>Measured</b> {base != null ? base.toFixed(3) + " m" : "—"}　{" "}
        <b style={{ color: "#b75a0a" }}>LSTM +{h}h</b>{" "}
        {row?.predicted_m != null
          ? row.predicted_m.toFixed(3) + " m"
          : "Unavailable"}
        　
        {delta != null
          ? delta.toFixed(2) +
            " cm · " +
            (delta > 0.1 ? "Rising" : delta < -0.1 ? "Falling" : "Stable")
          : row?.reason}
      </p>
      <Trend
        key={h + String(origin)}
        zoom
        points={[
          ...points,
          ...forecasts.filter(
            (p) => p.horizon_hours <= h && p.predicted_m != null,
          ),
        ]}
      />
    </>
  );
}
