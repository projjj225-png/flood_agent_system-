import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { TrustScorePanel } from "../Command";
import { parseDashboard } from "../api";
import type { EvidenceTrust } from "../types";
import trust from "./fixtures/trust_simulated.json";
import simulation from "./fixtures/simulated_high_risk.json";
import real from "./fixtures/real_stale.json";

const text = (value: EvidenceTrust | undefined) => renderToStaticMarkup(
  <TrustScorePanel trust={value} />).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

it("renders the actual backend score, scope and factor explanations", () => {
  const shown = text(trust as EvidenceTrust);
  expect(shown).toContain(trust.score.toFixed(1) + " / 100");
  expect(shown).toContain("SIMULATED EVIDENCE");
  expect(shown).toContain("not flood risk");
  expect(shown).toContain("weight 50%");
  expect(shown).toContain(trust.agents.river.factors.freshness.explanation);
});

it("distinguishes a zero score from an unavailable assessment", () => {
  expect(text({ ...trust, score: 0 } as EvidenceTrust)).toContain("0.0 / 100");
  expect(text(undefined)).toContain("Unavailable");
  expect(text(undefined)).not.toContain("0.0 / 100");
});

it("explains score caps and audit failures", () => {
  const shown = text({ ...trust, caps_applied: [{ reason: "unusable_river", maximum: 59 }] } as EvidenceTrust);
  expect(shown).toContain("Maximum 59");
  expect(text({ status: "UNAVAILABLE", score: null, band: "UNAVAILABLE", agents: {},
    caps_applied: [], reasons: ["WORKFLOW_AUDIT_INCOMPLETE"], disclaimer: trust.disclaimer })).toContain("Workflow audit incomplete");
});

it("accepts backend trust documents and older responses without trust", () => {
  expect(parseDashboard({ ...simulation, trust }).ok).toBe(true);
  expect(parseDashboard(simulation).ok).toBe(true);
});

it.each([NaN, Infinity, -1, 101, "90", null])("rejects invalid score %s", score => {
  expect(parseDashboard({ ...simulation, trust: { ...trust, score } }).ok).toBe(false);
});

it("rejects simulation scores in real mode and malformed factor records", () => {
  expect(parseDashboard({ ...real, trust }).ok).toBe(false);
  expect(parseDashboard({ ...simulation, trust: { ...trust, agents: { river: {} } } }).ok).toBe(false);
  expect(parseDashboard({ ...simulation, trust: { ...trust, caps_applied: null } }).ok).toBe(false);
});
