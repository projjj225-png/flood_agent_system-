import { afterEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Command } from "../Command";
import type { DashboardDoc } from "../types";
import fixture from "./fixtures/real_stale.json";

afterEach(() => vi.unstubAllGlobals());

function show(traffic: NonNullable<DashboardDoc["monitoring"]>["traffic"]) {
  vi.stubGlobal("location", { hash: "#agent-monitoring" });
  const doc = { ...fixture, monitoring: { permissions: {}, external: [], traffic } } as DashboardDoc;
  return renderToStaticMarkup(<Command doc={doc} analysis={null} error="" researchError=""
    online={true} refresh={() => {}} />).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
}

it("identifies fabricated route evidence and displays blocked routes", () => {
  const text = show({ status: "ROUTE_BLOCKED", is_simulated: true,
    summary: { segments_available: 7, segments_total: 7, routes: { EVAC_PRIMARY_NH81: "BLOCKED" } } });
  expect(text).toContain("SIMULATED traffic");
  expect(text.toLowerCase()).toContain("simulation only");
  expect(text).toContain("EVAC_PRIMARY_NH81 · BLOCKED");
});

it("shows the reason unavailable traffic cannot establish usable roads", () => {
  const text = show({ status: "UNAVAILABLE", reasons: ["TRAFFIC_STALE"] });
  expect(text).toContain("No road observations");
  expect(text.toLowerCase()).toContain("traffic stale");
  expect(text).not.toContain("undefined of undefined");
});

it("shows validated live route conditions without simulation labels", () => {
  const text = show({ status: "ROUTES_USABLE", is_simulated: false,
    summary: { segments_available: 7, segments_total: 7, routes: { EVAC_PRIMARY_NH81: "FREE_FLOW" } } });
  expect(text).toContain("7 of 7 segments available");
  expect(text).toContain("Provider-reported route evidence");
  expect(text).not.toContain("SIMULATED traffic");
});
