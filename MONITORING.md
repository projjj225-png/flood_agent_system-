# Upper Anicut continuous research monitor

## Start and stop

From PowerShell in the workspace, run

```powershell
Set-Location "$HOME\Downloads\flood-project-latest"
.\start_project.ps1
```

If Windows blocks local scripts, use `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_project.ps1`. Use `.\stop_project.ps1` to stop both services. The launcher also accepts -NoBrowser. Open [the dashboard](http://127.0.0.1:5173). Its /api/monitor proxy targets the existing Python server on 127.0.0.1 port 8766. Use [Developer testing](http://127.0.0.1:5173/#developer-testing) for accelerated local scenarios. Return to Overview for automatic monitoring. No user controls are needed for continuous collection. Keep the computer awake and the backend running.

## Station and source selection

The [CWC Cauvery resource](https://nwdp.nwic.gov.in/en/dataset/river-water-level-telemetry-hourly-central-water-commission-cwc/resource/d027c5ac-379d-4ac2-8ced-97b02b6edbc0) scan on 23 December yielded 26,627 resource rows and 1,937 Upper Anicut rows, with 1,136 accepted and 801 rejected. The suggested 438-row data/raw/cwc_cauvery_2026.json file was absent. The [diagnostic](NWDP_REPORT.json) records the actual parsed maxima, last 20 records and rejected counts. The local rule treats 72.000 m as a suspected placeholder. That excludes 01:00 through 05:00 IST on 1 September, leaving 71.999 m at midnight. It is an assumption, not confirmation of sensor failure. The provider gives no explanation for the subsequent gap.

RealRiverProvider and SimulatedRiverProvider normalize existing station-specific QC outputs. The unified publisher selects a verified fresh observation only when the station, datum, current value, timing, conflict status, recent quality and consecutive input window agree. The adapter uses the configured reduced-level datum and assumed IST interpretation. Station datum and official warning thresholds still need provider confirmation. Older readings keep their acquisition times. Both source workflows retain their own state and evidence scope. The provider interface feeds the unified selection, ledger and dashboard. The existing validators and risk engines continue using native evidence records within each source workflow. Source switching replaces the entire displayed series, without connecting the last point from one source to the first from another.

The simulated sensor uses 48 hours of dry synthetic initialization, interpolated historical monthly medians, two delayed rain stores, bounded asymmetric rise and recession and a correlated measurement offset. See [the model equations and diagnostic tables](CONTINUOUS.md). The sensor never consumes predictions. A missing weather window freezes the stores and restricts decisions. The main application uses a research copy of Open-Meteo weather and only provider-derived traffic when available. Fabricated routes are confined to developer scenarios. A source timeout does not count as zero rainfall or an open route.

## River Forecasting

The primary dashboard now uses outputs/river_lstm/rolling_final/LSTM_12.pt. See [the current inference replay](INFERENCE.json). Each input is a five-minute simulated or measured level sampled exactly at an IST clock hour. The most recent sensor timestamp can be later than the forecast origin. The dashboard uses only one source and session per window. It retains the original QC range, jump and placeholder checks and requires twelve consecutive valid hourly samples.

The checkpoint is loaded once by the sensor worker at startup. Its LSTM has nine inputs and twelve hidden units, followed by dropout (0.15, inactive in evaluation) and a five-output linear head. The training feature function supplies level, first difference, deviation from trailing six-value mean, trailing standard deviation, displacement from initial level, two log-transformed rain-gauge readings and two availability indicators. The archive lacks paired current gauge rainfall. The simulator uses the training missing-value encoding with both availability flags off. The stored means and scales normalize each feature before clipping to [-10,10]. The [1,12,9] float32 tensor enters the model in inference mode. Five direct centimetre residuals are divided by 100 and added to the origin level in metres. The persistence column holds the origin level. The model does not produce intervals.

For the 02:00 IST window on 24 December 2026, collection gaps from 20:45 to 21:20 and from 22:40 to 02:25 left 50 absent five-minute slots. The old resume path advanced once and recorded a single gap marker instead of simulating each missed step. The missing IST hours were 21:00, 23:00, 00:00, 01:00 and 02:00. No station or timezone change was required. Simulated replay now resumes from stored reservoir state, freezes rainfall stores during unobserved intervals and assumes no release override. Only absent slots are inserted. Explicit sensor failures remain invalid. Replayed values are labelled and excluded from scoring as future ground truth. No genuine CWC history is reconstructed.

The ledger reuses identical windows across refreshes and restarts. Five-minute samples do not become hourly model inputs. A missing checkpoint or an invalid window produces a labelled fallback or an unavailable forecast. Run the verification command below against the running simulated feed to independently reconstruct all five predictions from the database.

### Earlier single-channel gauge evaluation

The following table applies to upper_anicut_lstm.pt, the earlier recursive model retained for historical comparison. It does not evaluate the direct LSTM_12.pt model. The existing rolling evaluation for the direct model is in outputs/river_lstm/rolling_final/report.json.



The genuine historical dataset is data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv. Errors and widths are metres. [Full results](BACKTEST.json) and [evaluation methodology](CONTINUOUS.md).

|Lead|N|MAE|RMSE|R²|Persistence MAE|Coverage|Width|Direction|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|1h|489|0.0205|0.0288|0.9949|0.0197|41.10%|0.0250|48.06%|
|3h|388|0.0417|0.0536|0.9791|0.0363|24.74%|0.0376|45.10%|
|6h|270|0.0631|0.0771|0.9335|0.0466|33.33%|0.0787|43.70%|
|12h|155|0.0990|0.1131|0.7617|0.0487|9.03%|0.0789|45.16%|
|24h|68|0.1706|0.1819|−21.2289|0.0493|1.47%|0.0974|54.41%|

Persistence achieved lower MAE at every horizon. The historical residual bands under-cover severely. Weather evaluation uses retrospective reanalysis with unverified issue-time availability. Neither forecast should drive operational emergency decisions.

## Evidence and authorization

Each agent contributes an evidence ID, provenance, times, values, validation, quality, references and reasons. The publisher reports conflicting evidence first, then invalid, stale, degraded or valid. Independent checking is separate. NOT_CHECKED never establishes independent verification. A comparison references the other evidence IDs. The existing workflow bounds reverification attempts and escalates unresolved critical conflicts for human review. Neither weather nor a prediction provides independent gauge verification.

With all factors scored from 0 to 100, the agent score is 0.20 provenance + 0.20 freshness + 0.20 quality + 0.15 completeness + 0.15 consistency + 0.10 timestamp integrity. Provenance is multiplied by 0.5 + 0.5 × previous validation pass fraction over up to twelve checks. Repeated successes restore this component gradually. Unchecked consistency earns 40 points, simulated agreement 70, actual matching comparison 100 and invalid or conflicting evidence zero. Overall trust is 0.50 river + 0.30 weather + 0.20 traffic before caps. See config/trust_scoring.json. Confidence here is a rubric score, not a calibrated probability. Trust never grants a missing mandatory gate.

Prototype rules use 0.10 and 0.30 m/h rise rates, 64.5 and 115.6 mm observed daily rainfall, and 64.5 and 204.5 mm forecast rainfall. Simulation warning and danger levels are 75.0 and 75.6 m. LOW requires adequate evidence. Rising levels or heavy rainfall may produce MODERATE, rapid rise or very heavy rain HIGH, and danger-level or combined warning-level evidence CRITICAL. Missing critical evidence yields INDETERMINATE in the unified view. See config/risk_assessment.json for all combinations.

The separate state histories require distinct observations with at least 30 minutes between counted samples. NORMAL enters ALERT on one qualifying assessment. ALERT enters EMERGENCY on two qualifying assessments or returns to NORMAL after three normal observations spanning six hours. EMERGENCY enters RECOVERY on two improving observations spanning two hours. RECOVERY can escalate again or return to NORMAL after four normal observations spanning twelve hours with route clearance. A gap above three hours interrupts de-escalation. Failed eligibility preserves the confirmed state with restrictions.

Monitoring and evidence collection remain available. Forecasting and routine reports require eligible evidence. Alert allows additional checks and drafts. Emergency proposals require the correct state, evidence and human oversight. Recovery revokes emergency drafting and enables recession checks. The minimum weather and river score is 60. Routes require usable, fresh traffic and its trust gate. Control decisions use ALLOW, RESTRICT, BLOCK and ESCALATE. Simulated approvals are local. Real alerts and evacuation are blocked. Groq can prioritize verified facts but cannot execute a decision.

## Services, files and verification

Backend collection continues without a browser. The SQLite scheduler lock prevents another active scheduler. The defaults are five-minute synthetic readings, 15-minute weather and traffic retrieval, hourly NWDP and weather inference, five-second dashboard refresh and change-triggered Groq reviews. Provider failures use retry delays. SQLite stores observations, source history, evidence and decisions, forecasts and outcomes under outputs/hybrid. Developer sessions are separate under outputs/simulated_live. The original operational state file is left alone.

- Backend changes include src/river_provider.py, monitoring.py, continuous.py, exercise.py, hybrid.py, river_api.py, dashboard_service.py, weather_agent.py, trust_score.py, river_agent_workflow.py and llm_evidence.py.
- Frontend changes include frontend/src/App.tsx, Command.tsx, Exercise.tsx, types.ts, api.ts, command.css, __tests__/dashboard.test.tsx and frontend/verify-forecast.mjs.
- Verification and documentation include tests/test_monitoring.py, src/verify_monitor.py, INFERENCE.json, README.md, CONTINUOUS.md and this report.

Reproduce from the active workspace after startup using

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m src.verify_monitor
Set-Location frontend
npm.cmd run build
npm.cmd test
node verify-forecast.mjs
```

The final full backend run passed 1,012 tests. The focused rerun passed 80. Earlier failures involved the weather URL and a missing timestamp in a test fixture. Both were corrected. The production build and all 106 frontend tests passed. The Vite proxy returned the same snapshot as the backend. React server rendering covered all ten pages and isolated compatibility routes. This verification did not exercise a graphical browser. Startup stopped and restarted both project services, and the existing SQLite history was retained. Fresh CWC switching was verified with fixtures. The provider remained stale in the running application. The unattended 02:40 IST tick on 24 December increased the sensor table from 602 to 603 rows. The published timestamp matched the new SQLite record, route assessment stayed restricted and external alerts remained blocked. Groq reported RATE_LIMITED at this tick. Forecast error matching was exercised with test targets. At the final database inspection no matching real-time future targets had been recorded yet.

Remaining dependencies include current NWDP data, Open-Meteo coverage, valid TomTom and Groq credentials, provider quotas and an awake host. Keep FLOOD_LLM_API_KEY in the local .env or backend environment. TomTom uses TOMTOM_API_KEY in the backend environment. TomTom was unavailable at verification. Groq review status varied between completed, partial, waiting and rate-limited across runs. These conditions do not enable external actions.
