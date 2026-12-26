# Continuous Upper Anicut monitoring • 23 December 2026

> Historical implementation notes. See [the current application](MONITORING.md) for automatic source selection, the current sensor and traffic behavior, startup and test results.

## Startup

Run in Windows PowerShell from the project directory.

```powershell
Set-Location "$HOME\Downloads\flood-project-latest"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_project.ps1
```

[Dashboard](http://127.0.0.1:5173) uses Vite /api → 127.0.0.1 port 8766. Add -NoBrowser for unattended startup. Stop with `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\stop_project.ps1`. Keep the backend running when closing the browser. Windows sleep or shutdown interrupts sampling. Python with PyTorch, the local checkpoints and source archives, Node and npm are required. Preserve outputs/hybrid and outputs/simulated_live for continuity. The launcher checks the backend-only FLOOD_LLM_API_KEY in the environment or project .env without printing it. The original Groq models and endpoint are unchanged.

## NWDP diagnosis

At 20:11:48 IST the [official NWDP resource](https://nwdp.nwic.gov.in/en/dataset/river-water-level-telemetry-hourly-central-water-commission-cwc/resource/d027c5ac-379d-4ac2-8ced-97b02b6edbc0) returned 26,627 distinct resource rows over seven pages. The maximum observation across stations was 2 September 2026 05:00 IST. Only UPPER ANICUT matched the configured coordinates. Metadata checks passed. Three filtered pages contained 1,937 records and zero duplicate timestamps. The parser interprets DD-MM-YYYY HH:MM in the configured IST zone. The scan compared parsed timestamps independently of record ID order, outside the dashboard cache.

The latest raw station row was 1 September 05:00. All five hourly readings after midnight were 72.000 m, a suspected fill value under local QC, not a provider-confirmed fault. **71.999 m at midnight IST** was the last accepted observation, 2,732.197 hours old against a 3-hour freshness limit. December resource modification metadata does not date a reading. No fresher observations were found. The reason upstream publication stops is unknown. Of 801 rejected rows, 43 failed numeric parsing, 166 matched the placeholder, 566 were outside range and 26 failed spike checks. 1,136 passed.

Latest 20 station observations in chronological order. [Machine-readable report](NWDP_REPORT.json) includes the latest 20 accepted points separately.

|IST|m|Local QC|
|---|---:|---|
|2026-08-30 11:00|72.000|PLACEHOLDER_VALUE|
|2026-08-30 12:00|72.000|PLACEHOLDER_VALUE|
|2026-08-30 13:00|72.000|PLACEHOLDER_VALUE|
|2026-08-30 14:00|72.000|PLACEHOLDER_VALUE|
|2026-08-31 11:00|72.000|PLACEHOLDER_VALUE|
|2026-08-31 13:00|71.996|ACCEPTED|
|2026-08-31 16:00|71.985|ACCEPTED|
|2026-08-31 17:00|71.986|ACCEPTED|
|2026-08-31 18:00|71.993|ACCEPTED|
|2026-08-31 19:00|71.997|ACCEPTED|
|2026-08-31 20:00|71.999|ACCEPTED|
|2026-08-31 21:00|72.000|PLACEHOLDER_VALUE|
|2026-08-31 22:00|72.000|PLACEHOLDER_VALUE|
|2026-08-31 23:00|72.000|PLACEHOLDER_VALUE|
|2026-09-01 00:00|71.999|ACCEPTED|
|2026-09-01 01:00|72.000|PLACEHOLDER_VALUE|
|2026-09-01 02:00|72.000|PLACEHOLDER_VALUE|
|2026-09-01 03:00|72.000|PLACEHOLDER_VALUE|
|2026-09-01 04:00|72.000|PLACEHOLDER_VALUE|
|2026-09-01 05:00|72.000|PLACEHOLDER_VALUE|

## Forecast validation

Loaded outputs/river_lstm/upper_anicut_lstm.pt and outputs/weather_level/weather_direct.pt. Gauge inference uses 12 hourly QC levels, the checkpoint scaler and recursive one-hour deltas through 24 hours. Its test set is the chronological final 15% with continuous windows. Residual bands use validation quantiles. Hybrid samples hourly lags from five-minute history. Missing windows interrupt inference. A labelled damped-trend fallback can appear during initialization or insufficient history. Live publication retains the existing eligibility gates.

Weather inference uses 24 hourly steps, local and Musiri inputs, trailing accumulations through 72 hours, calendar features and separate outputs at 0/1/3/6/12/24 hours. The last input precedes origin by an hour. Backtesting checks checkpoint metadata, input order, source hashes, training normalization and target inversion. Training uses 2021–23 origins, calibration 2024 and testing 2025. Missing targets are masked per horizon. Inputs with gaps are rejected. Historical reanalysis lacks as-issued timestamps. **This retrospective test cannot certify operational availability at origin or exclude revisions.** No future forecast values were supplied. Split membership follows origin, so adjacent periods can share boundary target times.

The weather 90% interval uses a finite-sample absolute calibration-error quantile. At six hours the radius is 2.779 m. A centimetre-scale change inside overlapping bands is directionally uncertain. The interval covers 99.53% in the later sample. Gauge bands substantially under-cover. Muting weather channels to training means reduces weather MAE at six hours. This ablation provides no evidence of incremental weather skill there. Avoid operational reliance on either model. No intervals were narrowed.

All errors and widths in metres. Paired MAE and persistence compare identical cases with observed origins. Direction compares signed change rounded to millimetres on paired cases, using predicted nowcast as the weather forecast reference. Seasonal baseline uses training monthly medians. [Unrounded results](BACKTEST.json).

|Model|h|N|MAE|RMSE|R²|Paired N|Paired MAE|Persistence|Coverage|Width|Direction|Seasonal|Muted|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|gauge|1|489|0.0205|0.0288|0.9949|489|0.0205|0.0197|41.10%|0.0250|48.06%|—|—|
|gauge|3|388|0.0417|0.0536|0.9791|388|0.0417|0.0363|24.74%|0.0376|45.10%|—|—|
|gauge|6|270|0.0631|0.0771|0.9335|270|0.0631|0.0466|33.33%|0.0787|43.70%|—|—|
|gauge|12|155|0.0990|0.1131|0.7617|155|0.0990|0.0487|9.03%|0.0789|45.16%|—|—|
|gauge|24|68|0.1706|0.1819|-21.2289|68|0.1706|0.0493|1.47%|0.0974|54.41%|—|—|
|weather|1|3625|0.3199|0.7069|0.7514|3054|0.3020|0.0279|99.48%|5.6412|41.94%|0.3741|0.2389|
|weather|3|3625|0.3128|0.7048|0.7529|2846|0.2794|0.0359|99.50%|5.5684|46.84%|0.3741|0.2227|
|weather|6|3624|0.3237|0.7108|0.7487|2692|0.2959|0.0869|99.53%|5.5576|48.37%|0.3742|0.2298|
|weather|12|3623|0.3173|0.7015|0.7553|2569|0.2925|0.1365|99.61%|5.5430|51.03%|0.3743|0.2141|
|weather|24|3622|0.3237|0.7077|0.7509|2507|0.2845|0.1972|99.53%|5.4813|49.50%|0.3744|0.2312|

## Sensor, trust and authorization

Hybrid uses current Open-Meteo, a research-only weather copy and generated gauge and traffic. Initial 48-hour dry history is synthetic. The seasonal target interpolates QC monthly medians. A two-hour reservoir smooths current, 1h, 3h and 6h mean rainfall rates with weights .45/.25/.20/.10. A 12-hour store smooths the 12h and 24h mean rates equally. Target elevation adds min(2.4, .17 × runoff + .08 × antecedent), eight hours of optional release forcing and small correlated sinusoidal variation. Level relaxes toward target over 3h rising or 15h receding, limited to +.4 or −.25 m/h. This is an uncalibrated demonstration. Missing rain freezes stores and restricts decisions. Controls take effect next tick. SQLite keys prevent duplicate readings and missed slots are not backfilled as measurements.

Each agent score = .20 provenance + .20 freshness + .20 quality + .15 completeness + .15 consistency + .10 timestamps. Overall = .50 river + .30 weather + .20 traffic before caps. Internal checks alone earn 40/100 consistency, costing 9 agent points versus full agreement. Missing measurements and contradictions earn zero with separate reasons. Generated agreement earns 70. Simulated provenance starts at 75 and scales by .5 + .5 × recent validation pass rate over up to 12 previous checks. This measures synthetic evidence quality. Missing river caps overall at 29, unusable river at 59 and a missing agent at 79. Conflicts use the existing bounded reverification policy. Hybrid and scenario decisions require valid fresh weather and river scores ≥60 and additional evidence and audit checks. Simulated permissions follow committed simulation state. Real authorization still requires independently verified operational evidence and operator-controlled state.

The existing workflow evaluates observed risk and proposed transitions before final trust scoring. Trust can veto simulation commitment. Advisory forecasts are attached separately and cannot authorize actions. Live evaluation does not write the operator state file. All pages share the mode snapshot ID, including controls, health and asynchronous review changes. Historical queries remain separate, explicitly dated research artifacts.

## Background operation

config/continuous.json schedules weather and traffic every 900 s, NWDP every 3600 s, hybrid every 300 s and weather inference hourly. Weather expires after 1800 s. Provider failures back off from 60 s, with NWDP retry floor 300 s, capped at normal period. A dedicated SQLite transaction excludes a second scheduler. Live evaluation responds to evidence changes and expiry. The frontend polls every five seconds. Groq review is advisory, triggered by material changes and subject to provider cooldowns. Open-Meteo, NWDP, TomTom and Groq depend on connectivity and provider availability. TomTom was unavailable during verification. Groq completed all five roles in Hybrid and Live on separate runs. Scenario also encountered a provider rate limit.

## Changed files

- Provider and models — src/provider_report.py, src/research_backtest.py, src/weather_level_service.py, NWDP_REPORT.json and BACKTEST.json.
- Scheduling and evidence — src/continuous.py, src/hybrid.py, src/exercise.py, src/river_api.py, src/river_service.py, src/dashboard_service.py, src/river_agent_workflow.py, src/trust_score.py, src/risk_assessment.py, config/continuous.json and config/trust_scoring.json.
- Dashboard — frontend/src/App.tsx, Command.tsx, Exercise.tsx, WeatherEstimate.tsx, api.ts, types.ts and command.css.
- Verification and docs — tests/test_continuous.py, tests/test_exercise.py, frontend/src/__tests__/dashboard.test.tsx, frontend/verify-forecast.mjs, .gitignore, README.md and this report.

## Verification


The full backend run passed 1,008 tests before the last changes. A targeted backend rerun passed 94 tests. The final continuous suite passed six tests including the new snapshot-isolation case. The frontend passed 106 tests and a production build. A temporary-directory permission error on an additional run was resolved by running the Python tests in their usual workspace environment. The running proxy rendered ten routes across three modes with React server rendering. This checks data and markup, not visual browser interactions.

Verified startup and restart using the command above with -NoBrowser. The local database held 576 seed rows and three distinct clock-driven samples at 20:20, 20:25 and 20:30 IST across restarts. Repeated hybrid GETs returned the same version and run ID. CSV and health endpoints responded. Fresh and missing NWDP responses were tested with fixtures. Staleness was observed directly. Exercise tests cover rapid rise, emergency, restriction, conflict, recovery and return to normal. A real flood was not observed.

Reproduce from the project root with the application running. The provider command refreshes the diagnostic report and requires public network access.

```powershell
.\.venv\Scripts\python.exe -m src.provider_report
.\.venv\Scripts\python.exe -m src.research_backtest
.\.venv\Scripts\python.exe -m pytest -q
Set-Location frontend
npm.cmd run build
npm.cmd test
node verify-forecast.mjs
```
