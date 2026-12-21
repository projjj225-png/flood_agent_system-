import type { DashboardDoc, EvidenceRecord, RiskFactor, SimulatedDemoScenarioList } from "../types";
import { fmtAge, fmtNum, fmtTime, humanize, isNum, RISK_TONE, STATE_TONE } from "../format";
import { Badge, Unavailable } from "./common";
import { RiverChart } from "./charts";

type Props = {
  doc: DashboardDoc | null;
  loading: boolean;
  error: string | null;
  scenarios: SimulatedDemoScenarioList | null;
  scenariosError: string | null;
  scenario: string;
  startState: string;
  onScenarioChange: (value: string) => void;
  onStartStateChange: (value: string) => void;
  onRun: () => void;
};

const CONTRIBUTIONS: { label: string; factors: string[] }[] = [
  { label: "River level", factors: ["river_level_vs_threshold"] },
  { label: "River trend", factors: ["river_trend"] },
  { label: "Rainfall", factors: ["observed_rainfall", "rainfall_trend"] },
  { label: "Forecast", factors: ["forecast_rainfall"] },
];

function reasonsFor(record: EvidenceRecord): string[] {
  return [
    ...(record.validation?.findings ?? []).map((finding) => finding.detail),
    ...(record.validation?.error_codes ?? []).map(humanize),
    ...(record.uncertainty ?? []),
    ...(record.limitations ?? []),
  ].filter(Boolean);
}

function conflictLabel(record: EvidenceRecord, doc: DashboardDoc): string {
  if (record.contradicts_current_reading) return "Conflicts with current reading";
  const cross = doc.river?.cross_source_check;
  if (isNum(cross?.conflicts) && cross.conflicts > 0) return `${cross.conflicts} source conflict(s)`;
  return cross?.status ? humanize(cross.status) : "No conflict reported";
}

function EvidenceCard({ record, doc }: { record: EvidenceRecord; doc: DashboardDoc }) {
  const reasons = reasonsFor(record);
  const source = record.source?.label ?? record.source?.name ?? record.source?.provider ?? "Unknown source";
  const verification = record.verification?.status ?? "UNKNOWN";
  const validation = record.validation?.status ?? "UNKNOWN";
  return (
    <article className="demo-evidence-card">
      <header className="demo-card-head">
        <div>
          <strong>{record.kind ? humanize(record.kind) : "Evidence"}</strong>
          <span className="demo-evidence-id">{record.evidence_id}</span>
        </div>
        <Badge tone={verification === "VERIFIED" || verification === "ACCEPTED" ? "ok" : "caution"}>
          {humanize(verification)}
        </Badge>
      </header>
      <dl className="demo-evidence-grid">
        <div><dt>Source</dt><dd>{source}</dd></div>
        <div><dt>Observed</dt><dd>{fmtTime(record.observed_at)}</dd></div>
        <div><dt>Retrieved</dt><dd>{fmtTime(record.retrieved_at)}</dd></div>
        <div><dt>Freshness</dt><dd>{record.freshness?.status ?? "UNKNOWN"} · {fmtAge(record.freshness?.age_hours)}</dd></div>
        <div><dt>Data quality</dt><dd>{humanize(validation)}</dd></div>
        <div><dt>Conflict</dt><dd>{conflictLabel(record, doc)}</dd></div>
      </dl>
      <p className="demo-evidence-reasons">
        <strong>{reasons.length ? "Review notes" : "Verification"}</strong>
        {reasons.length ? reasons.join(" · ") : "No rejection findings reported for this record."}
      </p>
    </article>
  );
}

function factorSummary(factors: RiskFactor[], keys: string[]): string {
  const matching = factors.filter((factor) => keys.includes(factor.factor ?? ""));
  return matching.length
    ? matching.map((factor) => `${humanize(factor.rule_id)} — ${factor.description ?? factor.hazard_level ?? "triggered"}`).join(" ")
    : "No rule in this category contributed to the classification.";
}

export function SimulatedDemoPanel({
  doc, loading, error, scenarios, scenariosError, scenario, startState,
  onScenarioChange, onStartStateChange, onRun,
}: Props) {
  const river = doc?.river;
  const trend = river?.trend;
  const risk = doc?.risk;
  const evaluation = doc?.state?.evaluation;
  const evidenceRecords = doc?.evidence_layer?.records ?? [];
  const factors = risk?.risk_factors ?? [];
  const state = evaluation?.resulting_state ?? startState;
  const scenarioDescription = scenarios?.scenarios.find((item) => item.name === scenario)?.description;
  const thresholds = river?.thresholds;
  const points = river?.series?.points ?? [];
  const selectedScenarioAvailable = scenarios?.scenarios.some((item) => item.name === scenario) ?? false;

  return (
    <section className="demo-page" aria-labelledby="demo-title" aria-busy={loading}>
      <header className="demo-heading">
        <div>
          <p className="demo-eyebrow">Isolated test workflow · test data only</p>
          <h2 id="demo-title">Simulated Scenario Testing</h2>
          <p>Run river monitoring, evidence verification, risk assessment and state evaluation against a fixed scenario dataset.</p>
        </div>
        <Badge tone="neutral">Not operational data</Badge>
      </header>

      <section className="demo-controls" aria-label="Scenario controls">
        <div className="demo-control-grid">
          <label>
            Scenario
            <select value={scenario} disabled={!scenarios || loading}
                    onChange={(event) => onScenarioChange(event.target.value)}>
              {(scenarios?.scenarios ?? []).map((item) =>
                <option key={item.name} value={item.name}>{item.name}</option>)}
            </select>
          </label>
          <label>
            Starting disaster state
            <select value={startState} disabled={!scenarios || loading}
                    onChange={(event) => onStartStateChange(event.target.value)}>
              {(scenarios?.start_states ?? []).map((value) =>
                <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <button type="button" className="demo-run-button" onClick={onRun}
                  disabled={loading || !scenarios || !selectedScenarioAvailable}>
            {loading ? "Running scenario…" : "Run / Reload Scenario"}
          </button>
        </div>
        {scenarioDescription && <p className="demo-control-note">{scenarioDescription}</p>}
        {scenariosError && <p className="demo-error" role="alert">{scenariosError}</p>}
      </section>

      {error && <p className="demo-error" role="alert">{error}</p>}
      {loading && <Unavailable>Executing the selected simulated workflow…</Unavailable>}
      {!loading && !doc && !error && (
        <Unavailable>{scenarios ? "Choose a scenario and run it to view an evaluation." : "Loading simulated scenarios…"}</Unavailable>
      )}

      {doc && (
        <>
          <div className="demo-run-meta">
            <span>Completed {fmtTime(doc.generated_at)}</span>
            <span>Run <code>{doc.run_id ?? "—"}</code></span>
            <Badge tone="sim">{doc.data_label}</Badge>
          </div>

          <div className="demo-kpis" role="list" aria-label="Scenario overview">
            <article className="demo-kpi" role="listitem">
              <span>River level</span>
              <strong>{fmtNum(river?.level?.value_m, "m", 2)}</strong>
              <small>{fmtTime(river?.level?.observed_at)}</small>
            </article>
            <article className="demo-kpi" role="listitem">
              <span>River trend</span>
              <strong>{humanize(trend?.direction)}</strong>
              <small>{fmtNum(trend?.rate_of_change_m_per_hour, "m/h", 2)}</small>
            </article>
            <article className="demo-kpi" role="listitem">
              <span>Data quality</span>
              <strong><Badge tone={river?.recent_quality?.status === "ACCEPTABLE" ? "ok" : "caution"}>
                {river?.recent_quality?.status ?? "UNKNOWN"}
              </Badge></strong>
              <small>QC-checked evidence</small>
            </article>
            <article className="demo-kpi" role="listitem">
              <span>Evidence verification</span>
              <strong><Badge tone={doc.evidence_layer?.available ? "ok" : "danger"}>
                {doc.evidence_layer?.available ? "AVAILABLE" : "UNAVAILABLE"}
              </Badge></strong>
              <small>{evidenceRecords.length} record(s)</small>
            </article>
            <article className="demo-kpi" role="listitem">
              <span>Risk classification</span>
              <strong><Badge tone={RISK_TONE[risk?.risk_level ?? ""] ?? "unknown"}>
                {risk?.risk_level ?? "UNKNOWN"}
              </Badge></strong>
              <small>Confidence {risk?.evidence_quality?.confidence ?? "—"}</small>
            </article>
            <article className="demo-kpi" role="listitem">
              <span>Simulated state</span>
              <strong><Badge tone={STATE_TONE[state ?? ""] ?? "unknown"}>{state ?? "UNKNOWN"}</Badge></strong>
              <small>{humanize(evaluation?.outcome)}</small>
            </article>
          </div>

          <div className="demo-main-grid">
            <section className="demo-card">
              <header className="demo-section-head">
                <div><h3>River level</h3><p>QC-accepted scenario readings and configured TEST thresholds.</p></div>
                <Badge tone="neutral">{river?.station_id ?? "Test station"}</Badge>
              </header>
              {points.length ? (
                <RiverChart points={points} rejected={river?.series?.rejected ?? []}
                  warning={thresholds?.warning_level_m} danger={thresholds?.danger_level_m}
                  official={thresholds?.threshold_is_official} />
              ) : <Unavailable>No river-level series is available for this run.</Unavailable>}
              <div className="demo-threshold-note">
                TEST warning {fmtNum(thresholds?.warning_level_m, "m", 2)} · TEST danger {fmtNum(thresholds?.danger_level_m, "m", 2)}
              </div>
            </section>

            <section className="demo-card">
              <header className="demo-section-head">
                <div><h3>Risk assessment</h3><p>Classification produced by the risk engine for this run.</p></div>
                <Badge tone={RISK_TONE[risk?.risk_level ?? ""] ?? "unknown"}>{risk?.risk_level ?? "UNKNOWN"}</Badge>
              </header>
              <p className="demo-risk-meaning">{risk?.risk_level_meaning ?? risk?.hazard_indicated ?? "Assessment details unavailable."}</p>
              <div className="demo-contributions">
                {CONTRIBUTIONS.map((item) => (
                  <article key={item.label}>
                    <strong>{item.label}</strong>
                    <p>{factorSummary(factors, item.factors)}</p>
                  </article>
                ))}
              </div>
              <h4>Rules triggered</h4>
              <div className="demo-rule-list">
                {(risk?.rules_fired ?? []).length
                  ? risk!.rules_fired!.map((rule) => <Badge key={rule} tone="neutral">{humanize(rule)}</Badge>)
                  : <span className="muted">No rules reported.</span>}
              </div>
              <h4>Why this assessment</h4>
              <ul className="demo-plain-list">
                {(risk?.decision_trace ?? []).map((reason, index) => <li key={`${index}-${reason}`}>{reason}</li>)}
                {(risk?.human_review_reasons ?? []).map((reason, index) => <li key={`review-${index}`}>{humanize(reason)}</li>)}
              </ul>
              <h4>Evidence used by risk</h4>
              <p className="demo-evidence-link">
                River: {risk?.supporting_evidence?.river?.used_for_hazard ? "used" : "not used"}
                {risk?.supporting_evidence?.river?.evidence_id && ` · ${risk.supporting_evidence.river.evidence_id}`}
                {risk?.evidence_quality?.river_blocking_reasons?.length
                  ? ` · ${risk.evidence_quality.river_blocking_reasons.map(humanize).join(", ")}` : ""}
              </p>
              <p className="demo-evidence-link">
                Weather: {risk?.supporting_evidence?.weather?.used ? "used" : "not used"}
                {risk?.evidence_quality?.weather_not_used_reasons?.length
                  ? ` · ${risk.evidence_quality.weather_not_used_reasons.map(humanize).join(", ")}` : ""}
              </p>
              <h4>Recommended monitoring</h4>
              <ul className="demo-plain-list">
                {(risk?.recommended_monitoring_actions ?? []).map((action) =>
                  <li key={action.code}>{action.description ?? humanize(action.code)}</li>)}
                {!risk?.recommended_monitoring_actions?.length && <li>No additional actions reported.</li>}
              </ul>
            </section>

            <section className="demo-card demo-evidence-section">
              <header className="demo-section-head">
                <div><h3>Evidence verification</h3><p>Acceptance, freshness and conflicts from the evidence layer.</p></div>
                <Badge tone={doc.evidence_layer?.available ? "ok" : "danger"}>
                  {doc.evidence_layer?.available ? "VERIFIED BY WORKFLOW" : "UNAVAILABLE"}
                </Badge>
              </header>
              {evidenceRecords.length
                ? <div className="demo-evidence-list">
                    {evidenceRecords.map((record) =>
                      <EvidenceCard key={record.evidence_id} record={record} doc={doc} />)}
                  </div>
                : <Unavailable>No evidence records were returned for this evaluation.</Unavailable>}
              {doc.evidence_layer?.error && <p className="demo-error">{doc.evidence_layer.error}</p>}
            </section>

            <section className="demo-card">
              <header className="demo-section-head">
                <div><h3>Disaster-state evaluation</h3><p>Decision from the Disaster State Manager; this demo record is never persisted.</p></div>
                <Badge tone={evaluation?.outcome === "ACCEPTED" ? "ok" : "caution"}>
                  {humanize(evaluation?.outcome)}
                </Badge>
              </header>
              <div className="demo-state-flow">
                <div><span>Previous state</span><strong>{evaluation?.current_state ?? doc.start_state ?? "—"}</strong></div>
                <span aria-hidden="true">→</span>
                <div><span>Proposed next state</span><strong>{evaluation?.proposed_state ?? "No change"}</strong></div>
                <span aria-hidden="true">→</span>
                <div><span>Current simulated state</span><strong>{evaluation?.resulting_state ?? "—"}</strong></div>
              </div>
              <p className="demo-state-reason">{evaluation?.reason ?? "No state decision reason returned."}</p>
              {evaluation?.reasons?.length ? <ul className="demo-plain-list">
                {evaluation.reasons.map((reason, index) => <li key={`${index}-${reason}`}>{humanize(reason)}</li>)}
              </ul> : null}
              <h4>Transition history</h4>
              <ol className="demo-transition-list">
                <li>
                  <time>{fmtTime(evaluation?.evaluated_at)}</time>
                  <span>{evaluation?.current_state ?? doc.start_state ?? "—"} → {evaluation?.resulting_state ?? "—"}</span>
                  <Badge tone={evaluation?.outcome === "ACCEPTED" ? "ok" : "caution"}>
                    {humanize(evaluation?.outcome)}
                  </Badge>
                  <small>{evaluation?.reason ?? "No transition reason returned."}</small>
                </li>
                {(doc.state?.history ?? []).map((entry, index) => (
                  <li key={`${entry.evaluated_at}-${index}`}>
                    <time>{fmtTime(entry.evaluated_at)}</time>
                    <span>{humanize(entry.condition)} · {entry.risk_level ?? "—"}</span>
                    <small>{entry.reasons?.map(humanize).join(", ") || "State condition recorded."}</small>
                  </li>
                ))}
              </ol>
            </section>
          </div>

          <details className="demo-advanced">
            <summary>Advanced details · capability decisions and audit events</summary>
            <div className="demo-advanced-grid">
              <section>
                <h3>Capability decisions</h3>
                {(doc.safety?.decisions ?? []).length ? (
                  <ul className="demo-decision-list">
                    {doc.safety!.decisions!.map((decision, index) => (
                      <li key={`${decision.capability}-${index}`}>
                        <span>{humanize(decision.capability)}</span>
                        <Badge tone={decision.allowed ? "ok" : "warn"}>{decision.allowed ? "ALLOWED" : "DENIED"}</Badge>
                        <small>{humanize(decision.reason)}</small>
                      </li>
                    ))}
                  </ul>
                ) : <Unavailable>No capability decisions returned.</Unavailable>}
                <p className="demo-advanced-note">Simulated evidence cannot authorize real-world action.</p>
              </section>
              <section>
                <h3>Audit events</h3>
                {(doc.audit?.events ?? []).length ? (
                  <ol className="demo-audit-list">
                    {doc.audit!.events!.map((event, index) => (
                      <li key={`${event.at}-${index}`}>
                        <time>{fmtTime(event.at)}</time>
                        <strong>{humanize(event.event)}</strong>
                        <Badge tone={event.written ? "ok" : "danger"}>{event.written ? "RECORDED" : "WRITE FAILED"}</Badge>
                        {event.details && <code>{JSON.stringify(event.details)}</code>}
                      </li>
                    ))}
                  </ol>
                ) : <Unavailable>No audit events returned.</Unavailable>}
                {(doc.audit?.write_errors ?? []).map((writeError, index) =>
                  <p className="demo-error" key={`${index}-${writeError}`}>{writeError}</p>)}
              </section>
            </div>
          </details>
          {doc.execution_context?.state_record_persisted !== false && (
            <p className="demo-error" role="alert">This response did not confirm an isolated, non-persisted demo state record.</p>
          )}
        </>
      )}
    </section>
  );
}
