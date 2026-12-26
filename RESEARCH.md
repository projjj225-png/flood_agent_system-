# Flood monitoring research report

24 December 2026 · [Cycle data](RESEARCH.csv) · [Full experiment results](RESEARCH.json)

## How to reproduce

Open [Developer testing](http://127.0.0.1:5173/#developer-testing), choose **Run 14 isolated trials**, then export CSV. The saved results came from the backend through the frontend proxy. The runner resets each scenario in temporary storage and advances an hourly simulation clock. It uses controlled test feeds and local review decisions. No external warnings are sent. Each cycle records the state, risk, river trust, conflicts, rechecks, permissions, revocations and timing.

The 22 expected authorization decisions in `config/research_trials.json` were specified independently of the decision engine. All three methods use the same snapshots. State-only checks state eligibility. The second adds the applicable trust threshold. Both retain the proposal escalation requirement. The proposed method also applies evidence quality, corroboration, scope and review rules. A match requires the exact expected decision.

| Method | Correct | Incorrect |
|---|---:|---:|
| State only | 11 | 11 |
| State and trust | 17 | 5 |
| State, trust and evidence | 21 | 1 |

All three blocked advisory drafting at heavy rain hour 1. The expected decision was ALLOW. Risk had reached MODERATE while the state remained NORMAL. Drafting requires ALERT or an eligible higher state. The original expectation remains in the results for policy review.

The high-trust test supplied a 60 °C reading outside the configured prototype bounds. All three agents scored 86. The evidence gate restricted the monitoring report while the risk calculation remained LOW. In the delayed-gauge and outage trials, the state stayed EMERGENCY, river trust fell to 29 and drafting was restricted. During the normal phase, river trust of 86 could not authorize emergency drafting. The CSV uses UTF-8 with a byte order mark for Excel. It includes per-cycle inputs (river metres, precipitation in millimetres, blocked route count and temperature in Celsius), checks, scores, decisions and the expected-versus-actual probes. A cycle without a probe has no assigned pass or fail.

## Measurements

14 scenarios ran for 131 cycles in 15.047 seconds. Six injected conflict cycles were detected, with zero misses and zero false detections. One of six rechecks resolved immediately (16.67%). Four later received fresh agreement. One remained unresolved. Repeated disagreements in consecutive hours count separately. The largest single-cycle river trust drop across scenarios was 61.5 points at hour 10 of the emergency outage.

Mean elapsed times from the start of an affected tick were 80.899 ms to conflict detection, 61.450 ms to recording permission revocation and 43.020 ms to state transition. These are local processing times. They exclude field acquisition delays and human response times.

| Simulated hour | State | River trust | Emergency draft | Evidence review |
|---:|---|---:|---|---|
| 0 | NORMAL | 86 | BLOCK | ALLOW |
| 8 | ALERT | 86 | BLOCK | ALLOW |
| 13 | EMERGENCY | 90.5 | ALLOW | ALLOW |
| 18 | EMERGENCY | 90.5 | ALLOW | ALLOW |
| 19 | EMERGENCY | 65 | RESTRICT | ESCALATE |
| 20 | EMERGENCY | 64.38 | RESTRICT | ESCALATE |
| 21 | EMERGENCY | 63.75 | RESTRICT | ESCALATE |
| 22 | EMERGENCY | 75 | ALLOW | ALLOW |
| 33 | RECOVERY | 89.88 | BLOCK | ALLOW |
| 49 | NORMAL | 86 | BLOCK | ALLOW |
| 56 | NORMAL | 86 | BLOCK | ALLOW |

A simulated 0.8 m discrepancy exceeded the 0.005 m tolerance. Two unsuccessful rechecks triggered evidence review and revoked unrestricted drafting while the disaster state stayed EMERGENCY. Fresh agreement restored drafting after three simulated hours. Route review still required escalation at hour 22. No recorded decline fully recovered to its pre-drop score within its trial, so mean full recovery time is unavailable. Permission to draft never authorizes dispatch.

## Controls and limitations

The dashboard exposes checks, timestamps, evidence references, conflicts, recheck outcomes, scoped local reviews, permission changes and the forecast outlook. Trust weights are 20% each for provenance, freshness and quality, 15% each for completeness and consistency, and 10% for timestamps. Source points are multiplied by 0.5 plus half the recent validation pass rate. Repeated timestamps do not earn new successes. Unresolved conflicts cost an additional 15 points. Recovery starts with a ceiling of 75 and increases five points per distinct successful observation. Combined weights are river 50%, weather 30% and traffic 20%. Decisions check relevant sources separately.

Configured minimums are 0 for monitoring, 60 for forecasting and hydrological assessment, 70 for advisory drafting and routes, and 80 for sensitive proposals. Evidence and state requirements still apply. Reviews are local and scoped. Approval cannot override failed checks. The outlook uses existing forecasts, threshold distances, rainfall, rates and historical model error. Historical error is not a calibrated probability of flooding.

No new live independent gauge was installed. A secondary gauge needs explicit matching station, datum and metre units with a distinct independent instrument. Unavailable corroboration remains visible. Simulated agreement cannot establish real-world accuracy. These thresholds and the small deterministic sample require independent field validation. Timings vary with machine load.

## Verification

The complete Python suite passed 1,032 tests in 203.50 seconds with zero failures. All 106 frontend tests and the production build passed. React rendering checks covered ten dashboard pages, ten exercise pages, developer controls, live and historical forecasts and the frontend proxy. The running monitor returned 34 checks at 12:25 IST. Of these, 18 passed, 6 failed for unavailable traffic data and 10 were unavailable. Verification used programmatic rendering and HTTP requests.

## Monitoring and interface changes

The stored synthetic evaluation timestamps include gaps of 330, 225 and 195 minutes. The longest ended at 12:10 IST on 24 December. SQLite alone cannot distinguish a suspended computer from a stopped backend. The previous scheduler used long relative waits that could delay updates after resume. Collection now checks the wall clock at least every five seconds while waiting, retries a failed sensor cycle within 15 seconds and reports attempt, success and next collection times. Existing single-writer SQLite locking prevents simultaneous scheduler ownership. The service runs independently of the browser while the backend process and computer are running. Restart with `.\start_project.ps1` after shutdown. No OS startup task was installed.

The 12:25 IST snapshot reported 153 absent or reconstructed synthetic slots over 48 hours. The simulator can reconstruct missing levels. Historical state evaluations during downtime stay absent. The restart and clock-jump test covered recovery without forcing the laptop to sleep. Reviewed requests retain a single decision. Obsolete pending requests resolve automatically, and obsolete emergency proposals expire. Legacy closed-pending rows display as resolved with unknown resolution time.

The risk page leads with risk, confidence and distance to each threshold. Forecast direction is flagged as uncertain when movement is within the historical MAE. The dashboard keeps provenance visible, formats timestamps in IST and places detailed checks and full evidence identifiers behind expandable controls.

Validated genuine measurements take precedence even before twelve compatible genuine inputs exist. Forecast eligibility is evaluated separately. NWDP was stale during verification. Traffic data was unavailable, so route permissions stayed restricted. External dependencies include NWDP/CWC, Open-Meteo, TomTom route configuration and credentials, and Groq credentials and quota. The checkpoint and Groq configuration were left unchanged.

At 12:30 IST the scheduler collected the next sensor reading on time and scheduled 12:35. The active forecast used `LSTM_12.pt` with input shape [1, 12, 9], an origin of 12:00 IST and no fallback. After a local review cooldown, Groq completed all five roles. Weather, River, Traffic, Reviewer and Coordinator reports each returned VERIFIED. This status describes report grounding. Traffic evidence remained subject to its own availability checks. All 131 exported CSV rows matched the JSON results field by field.

## Files changed for this refinement

- Configuration — `config/research_trials.json`
- Evidence and decisions — `src/research_control.py`, `src/river_provider.py`
- Runtime and trials — `src/exercise.py`, `src/continuous.py`, `src/research_trials.py`
- Dashboard — `frontend/src/Research.tsx`, `frontend/src/Command.tsx`, `frontend/src/Exercise.tsx`, `frontend/src/types.ts`, `frontend/src/command.css`
- Verification — `frontend/verify-forecast.mjs`, `tests/test_research_control.py`, `tests/test_monitoring.py`
- Documentation and results — `RESEARCH.md`, `RESEARCH.json`, `RESEARCH.csv`
