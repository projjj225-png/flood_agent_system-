import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { LLMReviewPanel } from "../Command";
import { parseDashboard } from "../api";
import type { LLMReview } from "../types";
import simulation from "./fixtures/simulated_high_risk.json";
import real from "./fixtures/real_stale.json";

// Controlled contract example; this is not a live provider response.
const review: LLMReview = {
  schema_version: "1.0", status: "COMPLETED", reason: "Five roles completed.",
  disclaimer: "Claim/citation matching, not independent confirmation of source truth.",
  authorizes_actions: false, affects_risk_assessment: false, affects_disaster_state: false,
  scope: "simulated", is_simulated: true, snapshot_id: "a".repeat(64),
  decision_id: simulation.decision_id, cached: false, distinct_models: 2,
  reports: Object.fromEntries(["weather", "river", "traffic", "reviewer", "coordinator"].map(role => [role, {
    role, model: role === "reviewer" || role === "coordinator" ? "test-reviewer" : "test-analyst",
    status: "VERIFIED", grounding_score: 100,
    claims: [{fact_id: "data.scope", statement: "Evidence scope: simulated", evidence_ids: ["workflow:test"]}],
    advisories: [{code: "CONTINUE_MONITORING", message: "Continue monitoring; this report authorizes no action.", evidence_ids: ["workflow:test"]}],
    rejections: [],
  }])), disagreements: [],
};
const shown = (r?: LLMReview) => renderToStaticMarkup(<LLMReviewPanel review={r} />);

it("renders roles, model IDs, citations and a separate grounding score", () => {
  const html = shown(review);
  expect(html).toContain("SIMULATED EVIDENCE");
  expect(html).toContain("test-reviewer");
  expect(html).toContain("workflow:test");
  expect(html).toContain("100.0 / 100");
  expect(html).toContain("separate from the evidence trust score");
  expect(html).toContain("not independent confirmation");
});

it("shows unavailable or disabled inference without inventing a score", () => {
  expect(shown()).toContain("Unavailable");
  expect(shown()).not.toContain("100.0");
  const disabled = {...review, status: "DISABLED", reason: "Configure the endpoint.", reports: {}};
  expect(shown(disabled)).toContain("Configure the endpoint");
});

it("shows partial failures and rejected claims", () => {
  const partial = structuredClone(review);
  partial.status = "PARTIAL";
  partial.reports.river.status = "FAILED";
  partial.reports.river.grounding_score = null;
  partial.reports.river.error_code = "PROVIDER_TIMEOUT";
  partial.reports.reviewer.rejections = [{code: "VALUE_MISMATCH", fact_id: "risk.level"}];
  expect(shown(partial)).toContain("Provider timeout");
  expect(shown(partial)).toContain("Value mismatch");
  expect(parseDashboard({...simulation, llm: partial}).ok).toBe(true);
});

it("accepts valid reviews and older documents", () => {
  expect(parseDashboard({...simulation, llm: review}).ok).toBe(true);
  expect(parseDashboard(simulation).ok).toBe(true);
});

it.each([
  {authorizes_actions: true}, {affects_disaster_state: true}, {affects_risk_assessment: true},
  {snapshot_id: "old"}, {decision_id: "other"}, {is_simulated: false}, {scope: "real"},
  {reports: {river: {}}}, {reports: {}}, {disagreements: null}, {status: "DISABLED"},
])("rejects malformed, authoritative, or misbound reviews: %s", edit => {
  expect(parseDashboard({...simulation, llm: {...review, ...edit}}).ok).toBe(false);
});

it("rejects simulated reports in a real dashboard", () => {
  expect(parseDashboard({...real, llm: review}).ok).toBe(false);
});

it("shows cooldown, cache provenance and expiry without reusing expired claims",()=>{
  const until="2099-01-01T00:00:00Z"
  const paused=shown({...review,status:"PARTIAL",next_retry_at:until})
  expect(paused).toContain("Rate limited")
  expect(paused).toContain("Next eligible retry")
  expect(shown({...review,cached:true,expires_at:until})).toContain("Using cached report")
  const stale=shown({...review,cached:true,expires_at:"2000-01-01T00:00:00Z"})
  expect(stale).toContain("expired")
  expect(stale).not.toContain("Review completed")
})
