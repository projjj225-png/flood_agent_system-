import type {
  AnalysisDoc,
  ApiHealth,
  DashboardDoc,
  Mode,
  ScenarioList,
  SequenceDoc,
  SimulatedDemoScenarioList,
} from "./types";

export const POLL_SECONDS = 5;

type Result<T> = { ok: true; value: T } | { ok: false; error: string };
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const trustNumber = (v: unknown, maximum = 100) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= maximum;
const strings = (v: unknown) => Array.isArray(v) && v.every(x => typeof x === "string");
function validTrust(t: unknown, simulated: boolean): boolean {
  if (!isRecord(t) || !["SCORED", "UNAVAILABLE"].includes(String(t.status)) || typeof t.band !== "string"
      || typeof t.disclaimer !== "string" || !strings(t.reasons) || !isRecord(t.agents)
      || !Array.isArray(t.caps_applied)) return false;
  if (t.status === "SCORED" ? !trustNumber(t.score) || t.is_simulated !== simulated
      || typeof t.data_label !== "string" : t.score !== null) return false;
  if (!t.caps_applied.every(c => isRecord(c) && typeof c.reason === "string" && trustNumber(c.maximum))) return false;
  return Object.values(t.agents).every(a => isRecord(a) && trustNumber(a.score)
    && trustNumber(a.weight, 1) && trustNumber(a.contribution) && typeof a.present === "boolean"
    && strings(a.reasons) && isRecord(a.factors) && Object.values(a.factors).every(f =>
      isRecord(f) && trustNumber(f.score) && trustNumber(f.weight, 1)
      && trustNumber(f.contribution) && typeof f.explanation === "string"));
}

function validLLM(v: unknown, simulated: boolean, decision: unknown): boolean {
  if (!isRecord(v) || v.schema_version !== "1.0" || typeof v.reason !== "string"
      || typeof v.disclaimer !== "string" || v.authorizes_actions !== false
      || v.affects_risk_assessment !== false || v.affects_disaster_state !== false
      || !isRecord(v.reports) || !Array.isArray(v.disagreements)
      || !["DISABLED", "NOT_CONFIGURED", "BLOCKED", "BUSY", "RATE_LIMITED", "AUDIT_FAILED", "UNAVAILABLE", "COMPLETED", "PARTIAL"].includes(String(v.status))) return false;
  if(v.previous_review!==undefined){
    const prev=v.previous_review
    if(!isRecord(prev)||prev.previous_review!==undefined||prev.cached!==true||
       typeof prev.decision_id!=="string"||typeof prev.expires_at!=="string"||
       !validLLM(prev,simulated,prev.decision_id))return false
  }
  const complete = ["COMPLETED", "PARTIAL"].includes(String(v.status));
  const roles = ["weather", "river", "traffic", "reviewer", "coordinator"];
  if (complete ? Object.keys(v.reports).length !== roles.length || !roles.every(role => Object.prototype.hasOwnProperty.call(v.reports, role))
    : Object.keys(v.reports).length !== 0) return false;
  if (complete &&
      (v.is_simulated !== simulated || (simulated ? v.scope !== "simulated" : !["real", "historical"].includes(String(v.scope)))
       || typeof v.snapshot_id !== "string" || !/^[a-f0-9]{64}$/.test(v.snapshot_id)
       || v.decision_id !== decision || typeof v.cached !== "boolean"
       || !Number.isInteger(v.distinct_models) || Number(v.distinct_models) < 1)) return false;
  const rejection = (r: unknown) => isRecord(r) && typeof r.code === "string"
    && (r.fact_id == null || typeof r.fact_id === "string");
  return v.disagreements.every(r => rejection(r) && isRecord(r) && typeof r.role === "string")
    && Object.entries(v.reports).every(([role, r]) =>
      roles.includes(role)
      && isRecord(r) && r.role === role && typeof r.model === "string"
      && ["VERIFIED", "PARTIAL", "REJECTED", "ABSTAINED", "FAILED", "SKIPPED"].includes(String(r.status))
      && (v.status !== "COMPLETED" || r.status === "VERIFIED")
      && (r.grounding_score === null || trustNumber(r.grounding_score))
      && (r.error_code === undefined || typeof r.error_code === "string")
      && (r.http_status === undefined || (Number.isInteger(r.http_status) && Number(r.http_status) >= 100 && Number(r.http_status) <= 599))
      && (r.provider_code === undefined || typeof r.provider_code === "string")
      && (r.retry_after_seconds === undefined || (typeof r.retry_after_seconds === "number" && Number.isFinite(r.retry_after_seconds) && r.retry_after_seconds >= 0))
      && Array.isArray(r.claims) && r.claims.every(c => isRecord(c) && typeof c.fact_id === "string"
        && typeof c.statement === "string" && strings(c.evidence_ids))
      && Array.isArray(r.advisories) && r.advisories.every(a => isRecord(a) && typeof a.code === "string"
        && typeof a.message === "string" && strings(a.evidence_ids))
      && Array.isArray(r.rejections) && r.rejections.every(rejection));
}

export function parseDashboard(value: unknown): Result<DashboardDoc> {
  if (!isRecord(value)) return { ok: false, error: "Invalid dashboard response: expected an object." };
  if (typeof value.error === "string") return { ok: false, error: value.error };
  if (value.schema_version !== "1.0") return { ok: false, error: "Unsupported or missing dashboard schema." };
  if (!["real", "simulated", "simulated_live"].includes(String(value.mode))) {
    return { ok: false, error: "Unknown dashboard mode." };
  }
  if (typeof value.generated_at !== "string" || typeof value.is_simulated !== "boolean") {
    return { ok: false, error: "Malformed dashboard metadata." };
  }
  if (typeof value.data_label !== "string") return { ok: false, error: "Malformed dashboard data label." };
  if (value.trust !== undefined && !validTrust(value.trust, value.is_simulated)) {
    return { ok: false, error: "Malformed or mislabelled evidence trust score." };
  }
  if (value.llm !== undefined && !validLLM(value.llm, value.is_simulated, value.decision_id)) {
    return { ok: false, error: "Malformed or mislabelled LLM review." };
  }

  const mode = value.mode as Mode;
  if (mode === "real") {
    if (value.is_simulated !== false || value.data_label !== "REAL DATA") {
      return { ok: false, error: "Real mode cannot contain simulated data." };
    }
  } else {
    if (value.is_simulated !== true) return { ok: false, error: "Simulated mode must be labelled simulated." };
    if (mode === "simulated_live") {
      if (value.data_label !== "SIMULATED LIVE" || !isRecord(value.simulation)) {
        return { ok: false, error: "Simulated-live data requires a simulation record." };
      }
        const simulation = value.simulation;
        if (simulation.authorizes_real_world_actions !== false) {
          return { ok: false, error: "Simulated-live mode cannot authorize real-world actions." };
        }
    } else if (value.data_label !== "SIMULATED DATA") {
      return { ok: false, error: "Simulated data is missing its label." };
    }
  }

  for (const key of ["weather", "river", "risk", "state", "safety", "evidence_layer", "audit"]) {
    if (key in value && value[key] !== undefined && value[key] !== null && !isRecord(value[key])) {
      return { ok: false, error: `Malformed dashboard section: ${key}.` };
    }
  }
  if (mode === "real") {
    for (const key of ["weather", "river", "risk"]) {
      const section = value[key];
      if (isRecord(section) && section.is_simulated === true) {
        return { ok: false, error: "Real mode contains simulated evidence." };
      }
    }
    const evidenceLayer = value.evidence_layer;
    if (isRecord(evidenceLayer) && Array.isArray(evidenceLayer.records)) {
      for (const record of evidenceLayer.records) {
        if (isRecord(record) && record.evidence_class === "SIMULATED") {
          return { ok: false, error: "Real mode contains simulated evidence." };
        }
      }
    }
  }

  const safety = value.safety;
  if (isRecord(safety)) {
    const authorization = safety.real_world_authorization;
    const decisions = safety.decisions;
    if (mode === "simulated_live" &&
        (Array.isArray(safety.pending_human_approval) && safety.pending_human_approval.length > 0)) {
      return { ok: false, error: "Simulated-live data cannot request human real-world approval." };
    }
    if (authorization && authorization !== "DENIED" && authorization !== "RESTRICTED") {
      return { ok: false, error: "The dashboard cannot display real-world authorization." };
    }
    if (Array.isArray(decisions)) {
      for (const decision of decisions) {
        if (isRecord(decision) && decision.allowed === true && decision.capability_class === "REAL_WORLD") {
          return { ok: false, error: "The dashboard cannot display granted real-world authority." };
        }
      }
    }
  }
  return { ok: true, value: value as unknown as DashboardDoc };
}

export function parseSequence(value: unknown): Result<SequenceDoc> {
  if (!isRecord(value)) return { ok: false, error: "Invalid sequence response." };
  if (typeof value.error === "string") return { ok: false, error: value.error };
  if (value.is_simulated !== true || typeof value.sequence !== "string" || !Array.isArray(value.steps)) {
    return { ok: false, error: "Sequence must be explicitly simulated." };
  }
  return { ok: true, value: value as unknown as SequenceDoc };
}

export function parseAnalysis(value: unknown): Result<AnalysisDoc> {
  if (!isRecord(value)) return { ok: false, error: "Invalid historical analysis response." };
  if (typeof value.error === "string") return { ok: false, error: value.error };
  if (value.mode !== "analysis" || value.is_simulated !== false ||
      value.schema_version !== "1.0" || typeof value.generated_at !== "string") {
    return { ok: false, error: "Malformed historical analysis metadata." };
  }
  if (value.data_label !== "HISTORICAL CWC DATA") {
    return { ok: false, error: "Historical CWC data must be clearly labelled." };
  }
  const forecast = value.forecast;
  if (!isRecord(forecast)) return { ok: false, error: "Historical analysis forecast block is malformed." };
  if (forecast.label !== "MODEL PREDICTION" ||
      forecast.affects_risk_assessment === true ||
      forecast.authorizes_actions === true) {
    return { ok: false, error: "Forecast cannot claim authority or risk impact." };
  }
  const live = forecast.live;
  const evaluation = forecast.evaluation;
  if (Array.isArray(live) && isRecord(evaluation)) {
    const horizons = Array.isArray(evaluation.horizons) ? evaluation.horizons : [];
    for (let i = 0; i < live.length; i++) {
      const point = live[i];
      const horizon = horizons[i];
      if (!isRecord(point)) continue;
      if (point.predicted_level_m !== null && point.predicted_level_m !== undefined &&
          (!(isRecord(horizon) && horizon.published === true))) {
        return { ok: false, error: "Unpublished model prediction." };
      }
    }
  }
  if (Array.isArray(live)) {
    for (const point of live) {
      if (isRecord(point) && (point.status === "FORECAST" || point.predicted_level_m != null)) {
        const status = String(point.status ?? "");
        const input = forecast.input;
        if (point.published !== true || status !== "FORECAST" || !isRecord(input) ||
            (input.status !== "FRESH" && input.status !== "FRESH_WITH_OBSERVATION")) {
          return { ok: false, error: "Published forecast is not fresh." };
        }
      }
    }
  }
  return { ok: true, value: value as unknown as AnalysisDoc };
}

async function request<T>(
  path: string,
  signal: AbortSignal,
  init: RequestInit = {},
  parser: (value: unknown) => Result<T>,
): Promise<Result<T>> {
  try {
    const response = await fetch(`/api${path}`, { ...init, signal, headers: init.headers });
    const value: unknown = await response.json();
    if (!response.ok) {
      const error = isRecord(value) && typeof value.error === "string"
        ? value.error
        : `API request failed (${response.status}).`;
      return { ok: false, error };
    }
    return parser(value);
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    return { ok: false, error: error instanceof Error ? error.message : "API request failed." };
  }
}

export const fetchHealth = async (signal: AbortSignal): Promise<ApiHealth> => {
  const response = await fetch("/api/health", { signal });
  if (!response.ok) return { reachable: false };
  const value: unknown = await response.json();
  return {
    reachable: true,
    monitoring: isRecord(value) && isRecord(value.monitoring)
      ? value.monitoring as unknown as ApiHealth["monitoring"]
      : undefined,
  };
};

export const fetchMonitor = (signal:AbortSignal) => request("/monitor",signal,{},parseDashboard);

export const fetchExercise = (signal: AbortSignal, mode:"exercise"|"hybrid"="exercise") => request("/"+mode,signal,{},value=>{
  if(isRecord(value)&&typeof value.error==="string") return {ok:false as const,error:value.error};
  if(isRecord(value)&&Boolean(value.hybrid)!==(mode==="hybrid")) return {ok:false as const,error:"Unexpected research mode"};
  if (!isRecord(value) || value.mode!=="simulated" || !isRecord(value.exercise))
    return {ok:false as const,error:"Exercise unavailable. Check the local server."};
  const review=value.exercise.review
  if(review!==undefined && (!isRecord(review)||typeof review.reviewed_decision!=="string"||!validLLM(review,true,review.reviewed_decision))) return {ok:false as const,error:"Invalid exercise review"}
  return parseDashboard(value)
});

export const fetchDashboard = (
  mode: Mode,
  scenario: string,
  state: string,
  signal: AbortSignal,
): Promise<Result<DashboardDoc>> => {
  const params = new URLSearchParams({ mode });
  if (mode === "simulated") params.set("scenario", scenario);
  if (mode === "simulated_live") params.set("scenario", scenario);
  if (mode !== "real") params.set("state", state);
  return request(`/dashboard?${params.toString()}`, signal, {}, parseDashboard);
};

export const fetchScenarios = (signal: AbortSignal): Promise<Result<ScenarioList>> =>
  request("/dashboard/scenarios", signal, {}, (value) => isRecord(value)
    ? { ok: true, value: value as unknown as ScenarioList }
    : { ok: false, error: "Invalid scenarios response." });

export const fetchSimulatedDemoScenarios = (signal: AbortSignal): Promise<Result<SimulatedDemoScenarioList>> =>
  request("/dashboard/simulated-demo/scenarios", signal, {}, (value) => isRecord(value)
    ? { ok: true, value: value as unknown as SimulatedDemoScenarioList }
    : { ok: false, error: "Invalid simulated-demo scenarios response." });

export const fetchAnalysis = (signal: AbortSignal): Promise<Result<AnalysisDoc>> =>
  request("/dashboard/analysis", signal, {}, parseAnalysis);

export const runSimulatedDemo = (
  scenario: string,
  state: string,
  signal: AbortSignal,
): Promise<Result<DashboardDoc>> =>
  request("/dashboard/simulated-demo/run", signal, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario, start_state: state }),
  }, parseDashboard);
