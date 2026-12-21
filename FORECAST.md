# Upper Anicut forecast runbook

The existing React app has two views. Live Monitoring reads the real evidence workflow. Historical Forecast Evaluation replays a selected origin on the held-out CWC series. A stored state is required to display an established disaster state. UNVERIFIED retains the restrictive capability policy. Forecast results grant no permissions.

## Start on this computer

Run `.\start_project.ps1` from the directory containing this file to launch the current API and frontend and open the dashboard. It verifies dependencies, starts the API on 8766 before Vite on 5173, and uses the dedicated Python environment on D when available. The previous API on 8765 lacks the historical route.

For manual startup, use PowerShell window 1:

~~~powershell
Set-Location 'C:\Users\harrs\Downloads\Final Year proj\Final Year proj\flood_project_v6_evidence_layer\proj'
$py = 'D:\UpperAnicutForecastEnv\Scripts\python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '2'
& $py -m src.river_api --host 127.0.0.1 --port 8766
~~~

PowerShell window 2

~~~powershell
Set-Location 'C:\Users\harrs\Downloads\Final Year proj\Final Year proj\flood_project_v6_evidence_layer\proj\frontend'
$env:API_PROXY_TARGET = 'http://127.0.0.1:8766'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --force
~~~

Open http://localhost:5173/ and select Historical Forecast Evaluation. The selector includes only independent test origins with a full preceding window and 24 subsequent consecutive observations. The network sees only the preceding window including the origin. Its one-hour delta is fed back for up to 24 steps. Actual targets are read separately for scoring.

## Reproduce from the project root

The installed D-drive environment contains the requirements. On another machine create a virtual environment, install the requirements and run npm.cmd ci in frontend. Keep the large raw CWC file locally. It and the trained outputs are excluded from Git.

~~~powershell
$py = 'D:\UpperAnicutForecastEnv\Scripts\python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '2'
& $py -m src.river_lstm_forecast audit
& $py -m src.river_lstm_forecast train | Out-Null
& $py -m src.river_multivariate
& $py -m src.river_forecast
& $py -m src.river_lstm_forecast historical --origin '2025-06-27T16:00:00+05:30'
& $py -m pytest -q
Set-Location frontend
npm.cmd run build
npm.cmd test
# Requires both servers running
node verify-forecast.mjs
~~~

## File audit and results

- src/cwc_adapter.py, src/hydro_analysis.py and src/river_monitoring_agent.py handle ingestion, station checks and QC. The raw file is data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv.
- src/river_lstm_forecast.py contains _network, continuous_samples, train, _batch_predict, evaluate_checkpoint, historical_forecast and forecast_now. src/river_forecast.py adapts the API. Architecture, pipeline and a lone .pt file existed before this run. The matching evaluation, scaler, training history and predictions were missing. The old HTTP service lacked the replay endpoint and the frontend lacked the selector.
- src/river_api.py and src/dashboard_service.py serve GET /dashboard?mode=real, /dashboard/analysis and /dashboard/historical-forecast?origin=ISO. URL-encode the positive timezone sign. frontend/src/App.tsx, api.ts, components/analysis.tsx, components/forecast.tsx, components/historical.tsx and components/sections.tsx implement these views.
- outputs/river_lstm/ contains upper_anicut_lstm.pt, scaler.json, dataset_quality.json, model_metadata.json, training_history.json, validation_candidates.json, evaluation.json and actual_vs_predicted.csv. The file outputs/frontend_evidence.json records two React-rendered result tables from the running proxy.
- 13,086 QC readings split by timestamp into 9,160 training, 1,963 validation and 1,963 test observations. No window crosses a gap or partition. The selected univariate 12-hour delta model used 3,174 training windows, 401 validation windows and 489 one-hour test windows. At epoch 9 scaled MSE was 0.00003580065 during training and 0.00000348660 on validation. Early stopping ended at epoch 14.
- The 6, 12, 24 and 48 hour runs have different eligible samples. Candidate scores average available horizon MAEs, so comparison is exploratory. The 48-hour candidate has no continuous 24-hour validation targets. The selected checkpoint failed all five publication gates. Minimum train/validation/test counts remain 300/100/100, minimum skill 2% on both splits and minimum interval coverage 80%.
- src/river_multivariate.py fits separate direct five-output research models. Inputs include Musiri level and CWC rain at both gauges joined by exact timestamp. Missing covariates have explicit masks. No missing measurement is counted as zero precipitation. Only 16 of 489 twelve-hour test windows had any Musiri level. No operational upstream relationship is assumed. See research/multivariate_*h.pt and matching JSON under outputs/river_lstm for scales, losses, coverage, predictions and metrics. The 12-hour experiment had 1h MAE 0.01962 m, only 0.26% better than persistence.
- NWDP CKAN resource d027c5ac-379d-4ac2-8ced-97b02b6edbc0 matched dataset 68600163-c5a0-4327-aa1a-fa7157b86cce. On 20 December 2026 the station scan returned 1,937 Upper Anicut rows. Latest raw 1 September 05:00 IST was a 72 m suspected fill. Latest accepted 1 September 00:00 IST was 71.999 m. Musiri also stopped on 1 September. The provider's resource update date does not establish station freshness. The live source saves each page under outputs/live. Cache reuse is limited by expiry and configured TTL.
- CWC rainfall resource c3bc98eb-53f8-4e2d-9e24-fb613d6ae8f3 from https://nwdp.nwic.gov.in/api/3/action/datastore_search was filtered by Station for UPPER ANICUT and MUSIRI. The two *_rain.json files preserve the returned results. Offset +05:30 and gauge datum remain assumptions. Tamil Nadu publishes Mettur storage and flow at https://www.tnagrisnet.tn.gov.in/home/reservoir/en . A time-aligned historical release series was unavailable for these runs.

## Optional authenticated manual gauge input

The API disables manual entry by default. Before starting the API, set GAUGE_TOKEN in that terminal to a private random bearer secret of at least 32 characters. For example, use the following command and run the API in the same shell. Do not store the token in the dashboard or repository.

~~~powershell
$env:GAUGE_TOKEN = & $py -c "import secrets; print(secrets.token_hex(32))"
~~~

Use POST /dashboard/manual-gauge over loopback. In an authorized client shell with the same secret, supply a JSON file containing station_id UPPER_ANICUT, operator, source_reference (gauge log identifier), and observations, an array of objects with observed_at (ISO timestamp with offset) and level_m (numeric metres). Submit 1 to 48 consecutive hours oldest first. A full 12 hours is needed by this checkpoint. Latest age must be at most three hours. Source attestation is recorded in the local audit log and cannot independently establish CWC verification. A batch is evaluated separately and never updates risk or state.

~~~powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8766/dashboard/manual-gauge' -Headers @{Authorization="Bearer $env:GAUGE_TOKEN"} -ContentType 'application/json' -InFile '.\gauge.json'
~~~
