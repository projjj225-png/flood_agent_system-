import { ExtendedEvaluation } from "./ExtendedEvaluation";
import { TrafficMap } from "./TrafficMap";
import { CheckpointValidation } from "./CheckpointValidation";
import { Experiments,Research,readable,EvidenceIds } from "./Research";
import { Primary, Performance, Controls, SourcePanel } from "./Exercise";
import { WeatherEstimate } from "./WeatherEstimate";
import { useState, useEffect, type ReactNode } from "react";
import {
  LayoutDashboard,
  RadioTower,
  ChartSpline,
  ShieldCheck,
  TriangleAlert,
  Workflow,
  LockKeyhole,
  History,
  ChartColumn,
  ScrollText,
  Waves,
  MapPin,
  RefreshCw,
  CloudSun,
  CloudRain,
  Car,
  Activity,
  ChevronRight,
  Menu,
  Database,
  type LucideIcon,
} from "lucide-react";
import type {
  ApiHealth,
  DashboardDoc as Doc, OperatingMode,
  AnalysisDoc,
  Decision,
  AuditEvent,
} from "./types";
import { fmtTime, fmtShort, fmtHour } from "./format";
import { Trend, Leads } from "./Trend";
import { HistoricalRun } from "./components/historical";
import { ForecastSection } from "./components/forecast";
import {
  HistoricalAnalysisSection,
  StationComparisonSection,
} from "./components/analysis";
import {
  RiskSection,
  RiverSection,
  WeatherSection,
  EvidenceSection,
} from "./components/sections";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const pages = [
  "Overview",
  "Agent Monitoring",
  "River Forecasting",
  "Evidence and Trust",
  "Risk Assessment",
  "Disaster States",
  "Capability Control",
  "Historical Evaluation",
  "Model Performance",
  "Audit Logs",
];
const icons = [
  LayoutDashboard,
  RadioTower,
  ChartSpline,
  ShieldCheck,
  TriangleAlert,
  Workflow,
  LockKeyhole,
  History,
  ChartColumn,
  ScrollText,
];
const slug = (i: number) => "#" + pages[i].toLowerCase().replace(/ /g, "-");
const title =
  "State-Aware Trust and Evidence-Driven Capability Control for Multi-Agent Flood Disaster Management";
const label = (v: unknown) =>
  v == null || v === ""
    ? "Unavailable"
    : readable(String(v))
        .replace(/_/g, " ")
        .toLowerCase()
        .replace(/^./, (c) => c.toUpperCase());
const unit = (n?: number | null, u = "") => (n == null ? "—" : n + " " + u);
function Tag({ v }: { v: unknown }) {
  const t = v === "OK" ? "OK" : label(v);
  return (
    <span
      className={
        "tag " +
        (/^(ok|connected|valid|available|verified|allowed|fresh|complete|active|acceptable)$/i.test(
          t,
        )
          ? "good"
          : /blocked|invalid|failed|critical/i.test(t)
            ? "bad"
            : /partial|stale|restricted|pending|degraded|insufficient/i.test(t)
              ? "warn"
              : "")
      }
    >
      {t}
    </span>
  );
}
function Panel({
  name,
  children,
  to,
  sub,
}: {
  name: string;
  children: ReactNode;
  to?: number;
  sub?: ReactNode;
}) {
  return (
    <section className="box">
      <div className="flex">
        <h2>{name}</h2>
        {to != null && (
          <a aria-label={pages[to]} href={slug(to)}>
            <ChevronRight size={18} />
          </a>
        )}
      </div>
      {sub && <small>{sub}</small>}
      {children}
    </section>
  );
}
function Row({ name, v }: { name: string; v: unknown }) {
  return (
    <div className="ln">
      {name}
      <Tag v={v} />
    </div>
  );
}
const states = ["NORMAL", "ALERT", "EMERGENCY", "RECOVERY"];
function confirmed(d: Doc) {
  if(d.exercise||d.monitored) return d.state?.persisted?.state ?? null;
  const s = d.state,
    e = s?.evaluation;
  return e?.outcome &&
    e.condition &&
    e.condition !== "INSUFFICIENT" &&
    e.outcome !== "INSUFFICIENT_EVIDENCE" &&
    d.risk?.risk_level &&
    d.risk.risk_level !== "INDETERMINATE" &&
    s?.persisted?.available &&
    s.persisted.state === e.current_state
    ? s.persisted.state
    : null;
}
function Progress({ d }: { d: Doc }) {
  const active = confirmed(d);
  return (
    <Panel name="Disaster state" to={5}>
      <div className="pathway">
        {states.map((v, i) => (
          <div
            key={v}
            style={{ color: ["#079973", "#cc8500", "#df4343", "#236dea"][i] }}
            className={active === v ? "current" : ""}
          >
            <i />
            {label(v)}
          </div>
        ))}
      </div>
      <p>
        {active
          ? label(active) + " · " + fmtTime(d.state?.persisted?.entered_at)
          : d.state?.evaluation?.reason || "State unverified"}
      </p>
    </Panel>
  );
}
const decision = (x: Decision) =>
  x.allowed === true
    ? x.human_approval_required
      ? "Pending human approval"
      : "Allowed"
    : x.reason === "CAPABILITY_DENIED"
      ? "Restricted"
      : "Blocked";
function agents(d: Doc) {
  const w = d.weather,
    r = d.river,
    k = d.risk,
    e = d.evidence_layer,
    t = d.monitoring?.traffic;
  const rec = (kind: string) =>
    e?.records?.find((x) => x.kind === kind)?.validation?.status;
  return [
    [
      "Weather Monitoring",
      CloudSun,
      w?.status,
      w?.source,
      w?.current?.time,
      unit(w?.current?.values?.temperature_2m, "°C") +
        " · Humidity " +
        unit(w?.current?.values?.relative_humidity_2m, "%"),
      rec("WEATHER_MODEL"),
      w?.reason ||
        (k?.supporting_evidence?.weather?.used
          ? "Weather contributed to risk assessment."
          : "Weather excluded from risk assessment."),
    ],
    [
      "River Monitoring",
      Waves,
      r?.status,
      r?.station_id,
      r?.level?.observed_at,
      unit(r?.level?.value_m, "m") +
        " · " +
        (r?.level?.role === "LAST_KNOWN_NOT_CURRENT"
          ? "Last known"
          : label(r?.level?.role)),
      rec("RIVER_LEVEL"),
      r?.trend?.direction || r?.trend?.reason || r?.freshness?.reason,
      k?.recommended_monitoring_actions?.[0]?.description,
    ],
    [
      "Traffic Monitoring",
      Car,
      t?.status || "Not connected",
      d.monitored ? "TomTom · " + (t?.status??"Unavailable") : t?.is_simulated ? "SIMULATED traffic" : "TomTom",
      t?.retrieved_at,
      t?.summary?.segments_total != null
        ? (d.tomtom?.usable??t.summary.segments_available) +
          " of " +
          t.summary.segments_total +
          (d.tomtom ? " usable segments" : " segments available")
        : "No road observations",
      t?.is_simulated ? "SIMULATION ONLY" : "Provider-reported route evidence",
      t?.summary && Object.keys(t.summary.routes).length > 0
        ? Object.entries(t.summary.routes)
            .map(([id, v]) => id + " · " + v)
            .join(", ") + (t.reasons?.length ? " · " + t.reasons.map(label).join(", ") : "")
        : t?.reasons?.map(label).join(", ") || "Route conditions unknown.",
    ],
    [
      "Evidence Verification",
      ShieldCheck,
      e?.available ? "Active" : "Unavailable",
      "Evidence layer",
      e?.reference_time,
      unit(e?.records?.length, "records") +
        " · " +
        unit(e?.claims?.length, "claims"),
      d.exercise ? (d.exercise.eligible?"Research eligible":"Research restricted") : e?.available
        ? e.real_world_evidence_sufficient
          ? "Sufficient"
          : "Insufficient"
        : null,
      d.exercise?"Real-world authorization blocked.":e?.deny_reasons?.map(label).join(" · ") || e?.reason,
    ],
    [
      "Risk Assessment",
      TriangleAlert,
      k?.risk_level ? "Active" : "Unavailable",
      "Risk engine",
      k?.assessment_timestamp,
      label(k?.risk_level),
      k?.evidence_quality?.confidence,
      k?.risk_level_meaning,
      k?.recommended_monitoring_actions?.[0]?.description,
    ],
  ] as [
    string,
    LucideIcon,
    unknown,
    string | null | undefined,
    string | null | undefined,
    string,
    unknown,
    string | null | undefined,
    string?,
  ][];
}
function Location({ d }: { d: Doc }) {
  const { latitude: y, longitude: x } = d.location || {};
  return (
    <Panel name="Station location" sub={d.location?.description}>
      {x != null && y != null && (
        <>
          <iframe
            title="Upper Anicut station"
            src={`https://www.openstreetmap.org/export/embed.html?bbox=${x - 0.055},${y - 0.026},${x + 0.055},${y + 0.026}&layer=mapnik&marker=${y},${x}`}
          />
          <a
            target="_blank"
            rel="noreferrer"
            href={`https://www.openstreetmap.org/?mlat=${y}&mlon=${x}#map=14/${y}/${x}`}
          >
            {y}° N · {x}° E ↗
          </a>
        </>
      )}
    </Panel>
  );
}
function Overview({ d }: { d: Doc }) {
  const r = d.river,
    w = d.weather,
    k = d.risk,
    c = w?.current?.values;
  const rain =
    w?.hourly
      ?.filter((x) => x.kind === "FORECAST")
      .slice(0, 24)
      .map((x) => ({
        time: x.time,
        rain: x.rain_mm,
        chance: x.precipitation_probability_pct,
      })) || [];
  const cards: [LucideIcon, string, string, string, number][] = [
    [
      Waves,
      r?.level?.role==="LAST_KNOWN_NOT_CURRENT"?"Last known level":"River Level",
      unit(r?.level?.value_m, "m"),
      fmtShort(r?.level?.observed_at),
      2,
    ],
    [
      CloudSun,
      "Current Weather",
      unit(c?.temperature_2m, "°C"),
      "Humidity " + unit(c?.relative_humidity_2m, "%"),
      1,
    ],
    [CloudRain, "Rainfall", unit(c?.rain, "mm"), fmtShort(w?.current?.time), 1],
    [TriangleAlert, "Flood Risk", label(k?.risk_level), "Risk assessment", 4],
    [
      Workflow,
      "Disaster State",
      label(confirmed(d) || "Unverified"),
      label(d.state?.evaluation?.condition),
      5,
    ],
    [
      ShieldCheck,
      "Evidence Trust",
      d.trust?.status === "SCORED" && d.trust.score != null ? `${d.trust.score.toFixed(1)} / 100` : "Unavailable",
      d.trust?.is_simulated ? "Research assessment" : label(d.trust?.band),
      3,
    ],
  ];
  return (
    <>
      <div className="metrics">
        {cards.map(([I, n, v, s, i]) => (
          <a key={n} href={slug(i)} className="box">
            <i>
              <I size={20} />
            </i>
            {n}
            <strong>{v}</strong>
            <small>{s}</small>
          </a>
        ))}
      </div>
      <div className="pair wide">
        <Panel
          name="River level trend"
          to={2}
          sub={
            (d.exercise?"Synthetic sensor · metres · ":"Measured · metres · ") +
            (r?.level?.role === "LAST_KNOWN_NOT_CURRENT"
              ? "Last known"
              : label(r?.level?.role))
          }
        >
          <Trend points={r?.series?.points || []} />
        </Panel>
        <Panel
          name="Rainfall forecast"
          sub={
            "Rain (mm) and precipitation chance (%) · " +
            fmtShort(rain[0]?.time)
          }
        >
          <Trend rain points={rain} />
          {rain.length > 0 && rain.every((p) => p.rain === 0) && (
            <small>0 mm forecast across this window</small>
          )}
        </Panel>
      </div>
      <div className="pair three">
        <Panel name="Agent health" to={1}>
          {agents(d).map(([n, I, v]) => (
            <div className="ln" key={n}>
              <I size={17} />
              {n}
              <Tag v={v} />
            </div>
          ))}
        </Panel>
        <Progress d={d} />
        <Location d={d} />
      </div>
      <div className="pair">
        <Panel name="Recent verification events" to={3}>
          {d.audit?.events
            ?.filter((e) => e.event === "evidence_validated")
            .slice(-5)
            .reverse()
            .map((e, i) => (
              <Row
                key={i}
                name={
                  fmtHour(e.at) +
                  " · " +
                  label(
                    d.evidence_layer?.records?.find(
                      (r) => r.evidence_id === e.details?.evidence_id,
                    )?.kind ?? e.event,
                  )
                }
                v={e.details?.status}
              />
            ))}
          {!d.audit?.events?.some((e) => e.event === "evidence_validated") &&
            "No validation events"}
        </Panel>
        <Panel name="Recent capability decisions" to={6}>
          {(d.permissions||d.exercise) ? Object.entries(d.permissions??d.exercise!.permissions).filter(([,v])=>v!=="BLOCK").slice(-5).map(([k,v])=><Row name={k} v={v} key={k}/>) : d.safety?.decisions?.length
            ? d.safety.decisions
                .slice(-5)
                .reverse()
                .map((x) => (
                  <Row
                    key={x.capability}
                    name={label(x.capability)}
                    v={decision(x)}
                  />
                ))
            : "No decisions recorded"}
        </Panel>
      </div>
    </>
  );
}
function actor(e: AuditEvent) {
  return label(
    e.details?.agent_id ??
      (e.event?.startsWith("claim") ? "Evidence" : e.event?.split("_")[0]),
  );
}
function Audit({ events }: { events: AuditEvent[] }) {
  const [q, set] = useState(""),
    [filter, pick] = useState("");
  const rows = events
    .filter(
      (e) =>
        (!filter || actor(e) === filter) &&
        (!q ||
          [actor(e), label(e.event), JSON.stringify(e)]
            .join(" ")
            .toLowerCase()
            .includes(q.toLowerCase())),
    )
    .reverse();
  return (
    <Panel name="Session timeline">
      <div className="flex">
        <input
          placeholder="Search events and details"
          value={q}
          onChange={(e) => set(e.target.value)}
        />
        <select
          aria-label="Agent"
          value={filter}
          onChange={(e) => pick(e.target.value)}
        >
          <option value="">All agents</option>
          {Array.from(new Set(events.map(actor))).map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
      </div>
      {rows.map((e, i) => {
        const x = e.details ?? {};
        return (
          <details key={e.at + "-" + i}>
            <summary>
              {fmtTime(e.at)} · {actor(e)} · <b>{label(e.event)}</b>{" "}
              <Tag
                v={
                  x.status ??
                  x.confidence ??
                  x.outcome ??
                  (e.written ? "Recorded" : "Unconfirmed")
                }
              />
            </summary>
            <p>
              Evidence · {label(x.status ?? x.evidence_status ?? x.confidence)}
              　 Decision ·{" "}
              {x.allowed != null
                ? decision(x as Decision)
                : label(x.outcome ?? x.risk_level ?? x.status)}
              　{label(x.reason ?? x.findings ?? x.explanation ?? x.capability)}
            </p>
            <pre>{JSON.stringify(e, null, 2)}</pre>
          </details>
        );
      })}
      {!rows.length && <p>No matching events</p>}
    </Panel>
  );
}
function Matrix({ d, history }: { d: Doc; history: Doc[] }) {
  const changes = history.flatMap((snapshot, i) => {
    const prior = history[i - 1];
    if (
      !prior ||
      !snapshot.state?.state_used_for_capability_checks ||
      prior.state?.state_used_for_capability_checks ===
        snapshot.state.state_used_for_capability_checks
    )
      return [];
    return (snapshot.safety?.decisions ?? []).flatMap((x) => {
      const old = prior.safety?.decisions?.find(
        (y) => y.capability === x.capability,
      );
      return old && decision(old) !== decision(x)
        ? [
            fmtTime(snapshot.generated_at) +
              " · " +
              label(x.capability) +
              " · " +
              decision(old) +
              " → " +
              decision(x),
          ]
        : [];
    });
  });

  const m = d.monitoring,
    s = d.safety;
  return (
    <Panel
      name="Authorization matrix"
      sub={
        "Policy context · " +
        label(d.state?.state_used_for_capability_checks) +
        " · " +
        label(d.state?.state_basis)
      }
    >
      <p>
        Real-world authorization <Tag v={s?.real_world_authorization} /> · Human
        review cannot be bypassed.
      </p>
      <div style={{ overflowX: "auto" }}>
        <table>
          <thead>
            <tr>
              {[
                "Agent",
                "Capability",
                "State", "Trust requirement","Previous permission","Last change", "Permitted states",
                "Evidence gate",
                "Decision",
                "Explanation",
                "Human approval",
              ].map((x) => (
                <th key={x}>{x}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {s?.decisions?.map((x) => {
              const c = x.capability || "",
                event = d.audit?.events?.find(
                  (e) => e.details?.capability === c,
                );
              const external = m?.external.includes(c);
              return (
                <tr key={c}>
                  <td>{label(event?.details?.agent_id)}</td>
                  <td>{label(c)}</td><td>{d.state?.state_used_for_capability_checks}</td><td>{external?"Verified evidence required · score alone insufficient":"State policy"}</td><td>{d.live_changes?.[c]?.previous??"—"}</td><td>{fmtTime(d.live_changes?.[c]?.at)}</td>
                  <td>
                    {Object.entries(m?.permissions ?? {})
                      .filter(([, cs]) => cs.includes(c))
                      .map(([k]) => label(k))
                      .join(", ") || "Unavailable"}
                  </td>
                  <td>
                    {external
                      ? "Verified eligible evidence"
                      : m
                        ? "State policy"
                        : label(x.capability_class)}
                  </td>
                  <td>
                    <Tag v={decision(x)} />
                  </td>
                  <td>
                    {label(x.reason)}
                    {x.evidence_reasons?.map((v) => (
                      <div key={v}>{label(v)}</div>
                    ))}
                  </td>
                  <td>
                    {x.human_approval_required
                      ? "Required"
                      : external
                        ? "If eligible"
                        : x.human_approval_required === false
                          ? "No"
                          : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!s?.decisions?.length && "No policy decisions available"}
      {changes.length > 0 && (
        <>
          <h3>Decision changes after policy state updates</h3>
          {changes.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </>
      )}
      <h3>Evidence requirements</h3>
      {s?.evidence_assessment?.reasons?.map(label).join(" · ") ||
        label(s?.reason ?? s?.note)}
    </Panel>
  );
}
function States({ d }: { d: Doc }) {
  const s = d.state,
    p = s?.persisted,
    last = p?.last_transition;
  return (
    <>
      <Progress d={d} />
      <div className="pair">
        <Panel name="State record">
          <Row name="Previous" v={last?.from} />
          <Row name={d.exercise?"Last confirmed research state":"Verified current"} v={confirmed(d) || "Unverified"} />
          <Row
            name="Time in state"
            v={
              confirmed(d) && p?.entered_at
                ? (
                    (Date.parse(d.generated_at) - Date.parse(p.entered_at)) /
                    3600000
                  ).toFixed(1) + " hours"
                : null
            }
          />
          <Row name="Evaluation" v={s?.evaluation?.outcome} />
          {s?.evaluation?.persistence && <p>Progress · {s.evaluation.persistence.observations} / {s.evaluation.persistence.required_observations} readings · {s.evaluation.persistence.span_hours} / {s.evaluation.persistence.required_hours} hours</p>}
          <p>{s?.evaluation?.reasons?.map(label).join(" · ")}</p>
        </Panel>
        <Panel
          name="Transition and recovery requirements"
          sub="Prototype rules · distinct eligible observations"
        >
          {Object.entries(d.monitoring?.rules ?? {})
            .filter(
              ([key, rules]) => states.includes(key) && Array.isArray(rules),
            )
            .map(([from, rules]) => (
              <details
                key={from}
                open={
                  from === s?.evaluation?.current_state || from === "EMERGENCY"
                }
              >
                <summary>From {label(from)}</summary>
                {rules.map((r) => (
                  <p key={r.to}>
                    → {label(r.to)} · {r.when.map(label).join(" or ")} ·{" "}
                    {r.min_observations} reading(s) over ≥ {r.min_hours} h{" "}
                    {r.max_gap_hours && "· max gap " + r.max_gap_hours + " h"}
                  </p>
                ))}
              </details>
            ))}
        </Panel>
      </div>
      <Panel name="Transition history">
        {last
          ? fmtTime(last.at) +
            " · " +
            last.from +
            " → " +
            last.to +
            " · " +
            label(last.kind)
          : "No persisted transition reported"}
        <h3>Evidence evaluations</h3>
        {s?.history
          ?.slice()
          .reverse()
          .map((v, i) => (
            <Row
              key={i}
              name={fmtTime(v.evaluated_at) + " · " + label(v.risk_level)}
              v={v.condition}
            />
          ))}
      </Panel>
    </>
  );
}
export function LLMReviewPanel({ review, compact }: { compact?:boolean; review: Doc["llm"] }) {
  const previous=review?.previous_review
  if(previous?.cached&&previous.decision_id&&previous.expires_at)review=previous
  const expired=!!review?.expires_at&&!(Date.parse(review.expires_at)>Date.now())
  const limited=!!review?.next_retry_at||review?.status==="RATE_LIMITED"
  const connected=Object.values(review?.reports??{}).some(r=>!["FAILED","SKIPPED"].includes(r.status))
  if(expired)return <Panel name="Multi-model evidence review"><p>Cached report expired · waiting for a meaningful change</p></Panel>
  return <Panel name="Multi-model evidence review" sub={compact?"Advisory only":review?.is_simulated ? "SIMULATED EVIDENCE" : "Advisory only"}>
    <Row name="Groq" v={limited?"Rate limited":connected?"Connected":review?.status==="BUSY"?"Review pending":"Unavailable"}/>
    {review?.next_retry_at&&<Row name="Next eligible retry" v={fmtTime(review.next_retry_at)}/>}
    {review?.cached&&<p>Using cached report · original decision {review.decision_id?.slice(0,10)} · valid until {fmtTime(review.expires_at)}</p>}
    {review?.status==="COMPLETED"&&<p>Review completed</p>}
    <Row name="Review status" v={review?.status==="DISABLED" && review.reason?.startsWith("No material change") ? "Unchanged · no new review" : review?.status || "Unavailable"} />
    <p>{review?.reason || "No LLM review was supplied by the backend."}</p>
    <p>{review?.disclaimer || "Reports cannot authorize actions or change flood risk or disaster state."}</p>
    {review?.snapshot_id && <>
      <Row name="Evidence scope" v={review.scope} />
      <Row name="Distinct models" v={String(review.distinct_models)} />
      <Row name="Cached report" v={review.cached ? "Yes, original snapshot" : "No"} />
      <EvidenceIds ids={[review.snapshot_id]}/>
    </>}
    {Object.entries(review?.reports || {}).map(([role, report]) => <details key={role}>
      <summary>{label(role)} · {report.status} · {report.model}{report.cached?" · cached":""}</summary>
      <Row name="Response grounding" v={report.grounding_score == null ? "Unavailable" : `${report.grounding_score.toFixed(1)} / 100`} />
      <p>Claim and citation matching only; separate from the evidence trust score.</p>
      {report.error_code && <p>{label(report.error_code)}</p>}
      {report.http_status && <p>Provider HTTP status: {report.http_status}</p>}
      {report.provider_code && <p>Provider code: {report.provider_code}</p>}
      {report.retry_after_seconds != null && <p>Provider requested a wait of {report.retry_after_seconds} seconds when this report was generated.</p>}
      {report.claims.map(claim => <div key={claim.fact_id}>{claim.statement}<br /><small>Evidence: <EvidenceIds ids={claim.evidence_ids}/></small></div>)}
      {report.advisories.map(advice => <div key={advice.code}>{advice.message}<br /><small>Evidence: <EvidenceIds ids={advice.evidence_ids}/></small></div>)}
      {report.rejections.map((r, i) => <p key={i}>Rejected: {label(r.code)}{r.fact_id ? ` (${r.fact_id})` : ""}</p>)}
    </details>)}
  </Panel>;
}

export function TrustScorePanel({ trust }: { trust: Doc["trust"] }) {
  return <Panel name="Evidence Trust Score" sub={trust?.data_label || "Evidence reliability"}>
    <Row name="Score" v={trust?.status === "SCORED" && trust.score != null ? `${trust.score.toFixed(1)} / 100` : "Unavailable"} />
    <Row name="Previous score" v={trust?.previous??"No previous cycle"}/><Row name="Change" v={trust?.change??"—"}/>
    <Row name="Band" v={trust?.band || "UNAVAILABLE"} />
    <p>{trust?.disclaimer || "No trust assessment was supplied by the backend."}</p>
    {trust?.caps_applied.map(cap => <Row key={cap.reason} name={label(cap.reason)} v={`Maximum ${cap.maximum}`} />)}
    {trust?.status === "UNAVAILABLE" && <p>{trust.reasons.map(label).join(", ")}</p>}
    {Object.entries(trust?.agents || {}).map(([name, agent]) => <details key={name}>
      <summary>{label(name)}: {agent.present ? `${agent.score.toFixed(1)} / 100` : "Missing evidence"} · weight {Math.round(agent.weight * 100)}%</summary>
      <p>{label(agent.evidence_class)} · Contribution {agent.contribution.toFixed(1)} points</p>
      {Object.entries(agent.factors).map(([key, factor]) => <div key={key}>
        <Row name={label(key)} v={`${factor.score.toFixed(1)} / 100`} />
        <p>{factor.explanation}</p>
      </div>)}
      {agent.reasons.length > 0 && <p>{agent.reasons.map(label).join(", ")}</p>}
    </details>)}
    {trust?.config_version && <small>Scoring rubric: {trust.config_version}</small>}
  </Panel>;
}

function Trust({ d, history }: { d: Doc; history: Doc[] }) {
  const r = d.river,
    e = d.evidence_layer;
  const records = d.exercise ? d.exercise.timeline.map(t=>({time:fmtTime(t.time),score:t.trust})) : history
    .filter((x) => x.trust?.status === "SCORED" && x.trust.score != null
      && x.trust.config_version === d.trust?.config_version)
    .map((x) => ({
      time: fmtTime(x.generated_at),
      score: x.trust?.score,
    }));
  return (
    <>
      <div className="pair">
        <TrustScorePanel trust={d.trust} />
        <Panel name="Verification checklist">
          <Row name="Source reliability" v={r?.source_verification?.status} />
          <Row name="Freshness" v={r?.freshness?.status} />
          <Row
            name="Completeness · missing risk inputs"
            v={d.risk?.missing_data?.length}
          />
          <Row name="Data quality" v={r?.recent_quality?.status} />
          <Row
            name="Cross-source consistency"
            v={r?.cross_source_check?.status}
          />
          <Row
            name="Current conflicts"
            v={r?.cross_source_check?.conflicts_affecting_current_evidence}
          />
          <Row name="Historical reliability" v={d.exercise?"Up to 12 prior checks per research agent":"Recent validation checks"} />
        </Panel>
        <Panel
          name="Evidence trust history"
          sub="Score 0–100 · same scoring rubric · recorded this session"
        >
          {records.length ? (
            <ResponsiveContainer width="100%" height={235}>
              <LineChart data={records}>
                <XAxis dataKey="time" tickFormatter={(t) => t.slice(-9)} />
                <YAxis
                  type="number"
                  domain={[0, 100]}
                  width={86}
                />
                <Tooltip />
                <Line
                  dataKey="score"
                  stroke="#1477ee"
                  type="stepAfter"
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            "No trust score history yet"
          )}
        </Panel>
      </div>
      <Panel name="Source records">
        {e?.records?.map((x) => (
          <Row
            key={x.evidence_id}
            name={label(x.kind) + " · " + fmtTime(x.observed_at)}
            v={x.validation?.status}
          />
        ))}
        <details>
          <summary>Claims and verification details</summary>
          <EvidenceSection doc={d} />
        </details>
      </Panel>
    </>
  );
}
function Live({
  d,
  a,
  page,
  history,
}: {
  d: Doc;
  a: AnalysisDoc | null;
  page: number;
  history: Doc[];
}) {
  const f = d.lstm_forecast?.live ?? [],
    ev = a?.forecast?.evaluation;
  switch (page) {
    case 1:
      return (
        <>
          <div className="pair">
            {agents(d).map(
              ([
                n,
                I,
                status,
                source,
                time,
                value,
                verification,
                insight,
                action,
              ]) => (
                <Panel
                  key={n}
                  name={n + (n.includes("Monitoring") ? " Agent" : "")}
                  sub={source || "Source unavailable"}
                >
                  <div className="ln">
                    <I />
                    {value}
                    <Tag v={status} />
                  </div>
                  <p>{fmtTime(time)}</p>
                  <Row name="Evidence" v={verification} />
                  <p>{insight || "No further assessment available."}</p>
                  {action && <b>{action}</b>}
                </Panel>
              ),
            )}
          </div>
          <details>
            <summary>Source diagnostics</summary>
            <WeatherSection doc={d} />
            <RiverSection doc={d} />
          </details>
          {d.exercise?.review&&<p>Last change reviewed · {fmtTime(d.exercise.review.reviewed_at)}</p>}
          <LLMReviewPanel compact={d.monitored} review={d.exercise?.review??d.llm} />
        </>
      );
    case 2:
      if(d.exercise||d.monitored) return null;
      return (
        <>
          {" "}
          <details>
            <summary>
              CWC observations and gauge forecast ·{" "}
              {unit(d.river?.level?.value_m, "m")} ·{" "}
              {fmtTime(d.river?.level?.observed_at)}
            </summary>
            <Panel
              name="CWC gauge forecast"
              sub={
                d.river?.level?.role === "LAST_KNOWN_NOT_CURRENT"
                  ? "Last known · measured in metres"
                  : label(d.river?.level?.role) + " · measured in metres"
              }
            >
              <Leads
                points={d.river?.series?.points || []}
                base={f[0]?.latest_observed_level_m ?? d.river?.level?.value_m}
                origin={f[0]?.forecast_origin}
                forecasts={f.map((x) => ({
                  time: x.valid_for || "",
                  horizon_hours: x.horizon_hours,
                  reason: x.reason,
                  interval: x.interval_m,
                  predicted_m:
                    x.status === "FORECAST" &&
                    x.published &&
                    x.data_quality_status === "QC_ACCEPTED_FRESH" &&
                    x.valid_for &&
                    Date.parse(x.valid_for) > Date.now()
                      ? x.predicted_level_m
                      : null,
                }))}
              />
            </Panel>
          </details>
          <details>
            <summary>Historical LSTM_12.pt evaluation</summary>
            {ev ? (
              <HistoricalRun
                view="forecast"
                origins={ev.eligible_origins ?? []}
                horizons={ev.horizons ?? []}
              />
            ) : (
              "Evaluation not available"
            )}
          </details>
        </>
      );
    case 3:
      return <Trust d={d} history={history} />;
    case 4:
      if(d.control)return <details><summary>Risk engine diagnostics</summary><RiskSection doc={d}/></details>
      return (
        <>
          <div className="tabs">
            {["LOW", "MODERATE", "HIGH", "CRITICAL", "INDETERMINATE"].map(
              (v) => (
                <span
                  className={d.risk?.risk_level === v ? "selected" : ""}
                  key={v}
                >
                  {v}
                </span>
              ),
            )}
          </div>
          <RiskSection doc={d} title="Decision and contributing factors" />
        </>
      );
    case 5:
      return <States d={d} />;
    case 6:
      return (d.monitored||d.exercise)?<details><summary>Underlying real-world authorization checks at evaluation start</summary><Matrix d={d} history={history}/></details>:<Matrix d={d} history={history} />;
    case 9:
      return <Audit events={history.flatMap((x) => x.audit?.events ?? [])} />;
    default:
      return <Overview d={d} />;
  }
}
export function Command({
  doc: d,
  demo, mode,
  analysis: a,
  error,
  researchError,
  online,
  serviceHealth,
  refresh,
}: {
  demo?:boolean;
  mode?:OperatingMode;
  changeMode?:(next:OperatingMode)=>void;
  doc: Doc | null;
  analysis: AnalysisDoc | null;
  error: string;
  researchError: string;
  online: boolean | null;
  serviceHealth?: ApiHealth | null;
  refresh: () => void;
}) {
  const [forecastRevision, updateForecast] = useState(0);
  const route = () =>
    Math.max(
      0,
      pages.findIndex((_, i) => slug(i) === globalThis.location?.hash),
    );
  const [page, set] = useState(route),
    [open, toggle] = useState(false),
    [history, record] = useState<Doc[]>([]);
  useEffect(() => {
    const change = () => {
      set(route());
      toggle(false);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    if (d)
      record((h) =>
        h.some((x) => x.generated_at === d.generated_at)
          ? h
          : [...h.slice(-59), { ...d, lstm_forecast: undefined }],
      );
  }, [d]);
  const research = page === 7 || page === 8;
  const monitoringHealth = serviceHealth?.monitoring;
  const gaugeHealth = monitoringHealth?.gauge;
  const missing = (msg: string) =>
    msg ? (
      <div className="box" role="alert">
        {msg} <button onClick={refresh}>Retry</button>
      </div>
    ) : (
      <div className="loading" role="status">
        Loading observations…
      </div>
    );
  return (
    <div className="centre">
      <aside className={open ? "show" : ""}>
        <div className="identity">
          <Waves size={36} />
          <div>
            Cauvery<small>Flood Command Centre</small>
          </div>
        </div>
        {pages.map((name, i) => {
          const I = icons[i];
          return (
            <div key={name}>
              {[0, 3, 7].includes(i) && (
                <h4>
                  {i === 0
                    ? "Monitoring"
                    : i === 3
                      ? "Decision support"
                      : "Research & audit"}
                </h4>
              )}
              <a
                href={slug(i)}
                onClick={() => toggle(false)}
                aria-current={page === i ? "page" : undefined}
              >
                <I size={18} />
                {name}
              </a>
            </div>
          );
        })}
        <a href="#developer-testing"><Database size={18}/>Developer testing</a>
        <div className="prototype">
          <Database size={17} /> Research prototype
          <small>Decision support only</small>
        </div>
      </aside>
      <header>
        <button
          className="mobile"
          onClick={() => toggle(!open)}
          aria-label="Menu"
        >
          <Menu />
        </button>
        {mode==="exercise"&&<b>Isolated developer test</b>}
        <MapPin size={18} />
        <b>Upper Anicut</b>
        <span>Cauvery River · Tamil Nadu, India</span>
        <Tag
          v={online == null ? "API checking" : online ? "API connected" : "API offline"}
        />
        <button
          aria-label="Refresh data"
          title="Refresh data"
          onClick={() => {
            updateForecast((v) => v + 1);
            refresh();
          }}
        >
          <RefreshCw size={17} />
        </button>
      </header>
      <main key={page}>
        {mode === "real" && <section className="box" aria-live="polite" aria-label="Monitoring service health">
          <b>Monitoring service</b>{" "}<Tag v={monitoringHealth?.scheduler_status ?? (online ? "Starting" : "Unavailable")} />
          <span> Gauge source </span><Tag v={gaugeHealth?.status ?? "Waiting for first check"} />
          <p>Last valid gauge observation: {fmtTime(gaugeHealth?.last_valid_observation_at)}
            {" · "}Next retry: {fmtTime(gaugeHealth?.next_retry_at)}</p>
          {(gaugeHealth?.reason || monitoringHealth?.reason) &&
            <p role="status">{gaugeHealth?.reason || monitoringHealth?.reason}</p>}
        </section>}
        <div className="flex heading">
          <h1>{mode==="exercise"?"Developer testing":pages[page]}</h1>
          {research ? (
            <Tag v="Historical research" />
          ) : (
            <div className="flex">
              <Activity size={16} />
              Gauge <Tag v={d?.river?.freshness?.status} /> Updated{" "}
              {fmtTime(d?.generated_at)}
            </div>
          )}
        </div>
        {mode==="exercise"&&<p>Isolated test inputs · accelerated clock · open Overview to return to automatic monitoring.</p>}
        {mode==="exercise"&&<Experiments/>}
        {page===7&&<ExtendedEvaluation/>}
        {research&&<CheckpointValidation performance={page===8}/>}
        {d && (!research?<SourcePanel d={d} page={page}/>:<details><summary>Additional model benchmarks and source details</summary><SourcePanel d={d} page={page}/></details>)}
        {d?.monitored&&page===1&&<TrafficMap d={d}/>}
        {d?.exercise && <Controls d={d} page={page} refresh={refresh}/>}
        {d?.control&&<Research d={d} c={d.control} page={page} dev={mode==="exercise"} refresh={refresh}/>}
        {d?.monitored&&page===2&&<><Primary d={d}/><Performance d={d}/></>}
        {mode==="exercise"&&d?.exercise&&<details><summary>Computed forecast, verification and permissions</summary>
          <p>{d.exercise.forecast?.model??"Forecast withheld"} · {d.exercise.forecast?.rows.map(r=>"+"+r.hours+"h "+r.level+" m").join(" · ")}</p>
          {Object.entries(d.exercise.permissions).map(([name,value])=><p key={name}>{name} · {value}</p>)}</details>}
        {page === 2 && (d?.monitored||demo?<details><summary>Separate real-clock weather estimate</summary><WeatherEstimate revision={forecastRevision} snapshot={d?.snapshot_id?d.weather_estimate??null:undefined}/></details>:<WeatherEstimate revision={forecastRevision} snapshot={d?.snapshot_id?d.weather_estimate??null:undefined}/>)}
        {research ? (
          a ? (
            page === 7 ? (
              <details><summary>Earlier forecasting study</summary><ForecastSection doc={a} /></details>
            ) : (
              <>
                <details><summary>Earlier model benchmarks</summary><ForecastSection doc={a} performance /></details>
                <details>
                  <summary>Dataset quality and station comparison</summary>
                  <HistoricalAnalysisSection doc={a} />
                  <StationComparisonSection doc={a} />
                </details>
              </>
            )
          ) : (
            missing(researchError)
          )
        ) : d ? (
          <Live d={d} a={a} page={page} history={history} />
        ) : (
          <>
            {page === 2 ? (
              <details>
                <summary>CWC observations and gauge forecast</summary>
                {missing(error)}
              </details>
            ) : (
              missing(error)
            )}
          </>
        )}
        <footer>
          {d?.monitored?"Research assessment · External emergency actions disabled":title}
        </footer>
      </main>
    </div>
  );
}
