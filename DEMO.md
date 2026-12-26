# Upper Anicut review guide

This local research prototype represents Upper Anicut on the Cauvery at 10.888611 N, 78.580000 E. The UI uses Asia/Kolkata. All simulated actions are local records. The prototype cannot issue warnings, dispatch resources or execute evacuations.

## Start and stop

Open PowerShell in the project directory.

~~~powershell
Set-Location "$HOME\Downloads\flood-project-latest"
.\start_project.ps1
~~~

Open http://127.0.0.1:5173 if the browser does not appear. Use `-NoBrowser` for headless startup. Use `.\start_project.ps1 -Llm` with the existing FLOOD_LLM_API_KEY environment variable to enable Groq. Do not paste credentials into source files. The five roles review a frozen snapshot on meaningful changes, subject to provider limits. The review timestamp identifies that snapshot. The deterministic workflow continues independently.

Run `.\stop_project.ps1` from this folder to stop both servers. If local script execution is disabled, launch the specific file with `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_project.ps1`. Node.js with npm and Python are required. The launcher checks the Python environment and frontend dependencies. Preserve both the local data and ignored outputs when copying machines.

## Present the full cycle

1. Keep SIMULATION selected. Choose Automatic complete flood cycle, select 1 h / 5 s, and click Start. A new session begins with 48 prior hourly readings. Refreshing or opening another tab reads the same session. Pause freezes the clock. Resume uses the selected speed. Normal speed means one simulated hour per real hour.
2. Open Overview and expand Event timeline. At hour 4 rainfall starts. Compare scenario rainfall with the separate real-clock Open-Meteo row. Check the rising rate and the rule list on Risk Assessment.
3. Around hour 8 open Capability Control and compare monitoring, route checks and draft permissions. Open Disaster States to see distinct observations, time requirements and transition evidence.
4. Around hour 13 inspect the emergency proposal. Pause, read its evidence IDs and click Approve. The local audit records the decision. Resume. Approval never authorizes real action.
5. At hours 19–21 inspect Evidence and Trust. Disagreeing gauges trigger bounded rechecks, restrict permissions and withdraw the proposal. The last confirmed state remains visible with uncertainty. Risk is indeterminate. The clock continues.
6. After the gauges agree, reject the new request. The history factor recovers as clean observations replace failed checks. Check the recession, declining rainfall and sustained improvement. The exercise normally enters RECOVERY around hour 33 and NORMAL around hour 49. These are observed timings under the shipped rules, not scripted states. The clock pauses at hour 56, approximately 4 minutes 40 seconds plus any pauses.
7. On River Forecasting compare the solid observed line with dashed projections and the persistence column. Historical Evaluation replays eligible CWC origins. Model Performance separates the direct research experiment from the original recursive checkpoint. Expand Original evaluation for validation failures. Export the current session CSV before starting another session. Earlier sessions remain in SQLite.

## Individual scenarios

Start creates a new session. Reset creates one paused. Apply advances one hour using the new inputs and retains the existing state and observation history. A change of dropdown alone has no effect.

| Select | Steps to demonstrate |
|---|---|
| Normal conditions | Start and observe a stable baseline for three updates. Compare the gauge, weather and trust details. |
| Heavy rainfall | Start and watch forecast rainfall change before delayed runoff. Follow the accumulating 24-hour total for 8–12 updates. |
| Upstream reservoir release | Start and look for the release factor on Risk Assessment. Compare the rise with the dry weather. |
| Rapid river rise | Start and watch the rate and threshold crossings for 8–10 updates. |
| Severe flooding | Start and wait for two qualifying emergency observations. Inspect the approval request and choose Approve or Reject. |
| Recovery | Apply during an emergency to preserve state and follow de-escalation. Starting Recovery alone creates a high, falling gauge without a prior confirmed emergency. |
| Sensor failure | Apply to an active session. Examine withheld forecasts and restricted permissions. Wait over three simulated hours for stale status. Apply Normal conditions to resume readings. Poor recent quality may delay recovery. |
| Conflicting evidence | Apply during an emergency. Inspect the conflict and revoked proposal. Apply Severe flooding to restore agreeing readings. |
| Automatic complete flood cycle | Start and follow the full sequence above. |

Switch to LIVE for a separate external snapshot. Stale CWC data remain last known. Missing TomTom data limit route-dependent operations. The live state file is operator-controlled. No simulation writes to it. The live dashboard never substitutes exercise readings. The exercise clock can continue while viewing live data.

## Data and evaluation

The restored raw export is `data/cwc/rwl_tel_hr_cwc_009_2021_2025.csv`. The older normalized station CSV alone cannot supply the multi-station analysis. The registry checks identity, dates use the configured UTC offset, and the downstream QC pipeline rejects implausible values and invalid samples. Original conversion preserves questionable rows for inspection. The simulation reuses Upper Anicut QC and the separate test thresholds in `config/river_simulation.json`. Its forcing and rainfall lag are illustrative, without hydrological calibration.

The original gauge checkpoint is `outputs/river_lstm/upper_anicut_lstm.pt`. Its 12-hour level window, delta target, training scaler, version and dataset fingerprint are checked against the local pipeline. The research files include `evaluation.json`, `scaler.json`, `model_metadata.json` and the rolling checkpoints. Simulation forecasts are experimental. With no matching model or continuous window they use a labeled damped trend and persistence comparison. Historical residual bands are descriptive. None establish simulation accuracy.

The original recursive model produced the following held-out results, recalculated from saved test predictions. MAE and RMSE use metres. The 24-hour test sample is below the publication minimum.

| Hours | Pairs | MAE | RMSE | R² | Persistence MAE |
|---:|---:|---:|---:|---:|---:|
| 1 | 489 | 0.02052 | 0.02884 | 0.99491 | 0.01967 |
| 3 | 388 | 0.04166 | 0.05357 | 0.97909 | 0.03625 |
| 6 | 270 | 0.06313 | 0.07709 | 0.93346 | 0.04662 |
| 12 | 155 | 0.09897 | 0.11314 | 0.76171 | 0.04872 |
| 24 | 68 | 0.17064 | 0.18186 | -21.22890 | 0.04931 |

The weather estimator uses `outputs/weather_level/weather_direct.pt`, `metrics.json` and `seasonal_levels.json`. Open-Meteo availability is independent of the simulated weather. The following recovery commands regenerate artifacts if missing. Back up existing checkpoints before retraining. A missing raw CWC export must first be restored from the previous full project copy or the original provider.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m src.river_lstm_forecast audit
& $py -m src.river_lstm_forecast train
& $py -m src.rolling_forecast
& $py -m src.matched_windows
& $py -m src.weather_level_data
& $py -m src.train_weather_level
~~~

## Verification and storage

With the servers running, use the following commands.

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
Invoke-RestMethod http://127.0.0.1:8766/health
Set-Location frontend
npm.cmd run build
npm.cmd test
node verify-forecast.mjs
Set-Location ..
~~~

GET /exercise returns the current exercise. POST /exercise accepts local JSON controls. GET /exercise.csv exports the selected session. Via Vite prefix these paths with /api. SQLite stores compressed hourly snapshots under `outputs/simulated_live/exercise.sqlite`. Workflow and river logs are alongside it. The API archives live snapshots separately in `outputs/live/dashboard.jsonl`. Logs grow with use. Stop the servers before copying the database. After restart a saved non-normal scenario is paused. Resume it explicitly.
