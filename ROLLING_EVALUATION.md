# Upper Anicut retrospective evaluation

## Finding

The direct 12-hour LSTM reduced mean absolute error against persistence at all five leads on the previously inspected test period. This is an exploratory result. The candidate fails operational validation at every lead. No operational model or risk threshold was replaced.

| Lead | Matched n | Original MAE m | Persistence | Direct LSTM | GRU | Ridge | Direct RMSE m | Direct R? | Direct coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 h |489|0.02052|0.01967|0.01855|0.01869|0.01963|0.02785|0.99525|47.65%|
| 3 h |388|0.04166|0.03625|0.03538|0.03595|0.03823|0.04749|0.98357|38.66%|
| 6 h |270|0.06313|0.04662|0.04453|0.04446|0.04523|0.05669|0.96403|47.78%|
| 12 h |155|0.09897|0.04872|0.04315|0.04471|0.04327|0.05936|0.93440|52.26%|
| 24 h |68|0.17064|0.04931|0.04067|0.03967|0.04581|0.05060|-0.72073|47.06%|

## Audit

The original checkpoint, scaler, report and CSV remain in outputs/river_lstm. Original weight loading checks the station, version and data fingerprint. The audit checked training extrema, inverse scaling, the saved targets at exact lead times, and all 340 predictions across the 68 full origins against fresh inference (tolerance 0.0001 m). The original model adds predicted changes to scaled levels before inverse transformation. Its 24-hour signed bias was +0.17013 m, almost the full MAE. Accumulated upward drift dominates. The target SD was only 0.03857 m across seven dates. R? equals 1 minus squared RMSE divided by target variance. Even the improved RMSE of 0.05060 m exceeds this SD. Persistence and the test-mean reference for R? are different comparisons.

Every sample requires a consecutive measured lookback, an origin inside its partition, and every hour through the target. Long leads lose windows near gaps and split boundaries. At 24 hours there are only 60 validation pairs and 68 test pairs. Overlapping origins share measurements. These are not 68 independent events.

Intervals use the same validation residual 5th and 95th percentiles as before. Original 24-hour offsets were -0.0111 to +0.0863 m. Only 1 of 68 test observations fell inside. Validation to test change SD rose from 0.01645 to 0.02817 m at 1 hour and 0.03816 to 0.06158 m at 24 hours. The shifted bias and greater variability invalidate a stable-residual assumption. Direct coverage remains below 80%. The 3-hour validation MAE improvement was 1.39%, below 2%. Requirements remain 300/100/100 training, validation and test pairs, 2% skill on validation and test, and 80% coverage.

## Experiment design

The 12-hour comparison holds the old lookback fixed. Each 6, 12, 24 and 48 hour experiment fits a 12-unit LSTM, a 12-unit GRU and regularized Ridge to direct changes at five leads. Missing future labels are masked. Predictors are level, hourly difference, trailing six-hour mean deviation and standard deviation, change since window start, and log rainfall with explicit availability flags from both CWC stations. Rain timestamps use the archive's assumed IST convention. Arrival delays are unknown. A simultaneous measurement may not have been accessible in real time. No rain value was inferred from a missing record.

Two expanding training folds use 60% and 80% of eligible original training windows as boundaries and score the following blocks. Inputs and targets stay on their respective sides of the boundaries. The last 15% of each fit period supplies early stopping, with crossing windows excluded. The initial pilot used observation-count cutoffs which left only eight stopping windows at 12 hours. The final run uses window-based cutoffs for all lookbacks. Only rolling_final is used by the historical interface. Scaling is fitted inside each training split. The final 12-hour fit used 2,696 training and 466 stopping windows. AdamW, dropout, gradient clipping and smooth L1 on centimetre changes were used. Epoch 23 had training loss 1.96104 and stopping loss 2.04646. These are different units and objectives from the original scaled MSE.

Average rolling MAE favored GRU within each lookback. The interface shows the requested LSTM comparison and identifies the rolling choice. Selection of the old lookback and subsequent method development benefited from prior results. No confirmatory claim follows from reusing 2025. The 2026 station snapshot ending in September remains reserved. Checking only QC and continuity in upper_anicut_live_20261220T162438Z.csv found one 12-hour window with a +1h target and none at longer leads. No confirmation scores were computed.

Matched origin counts for 6 and 12 hours are 489/388/270/155/68. With 24 hours included they are 144/123/101/68/19. With all four lookbacks they are 17/13/7/0/0. Use matched_windows.json for cross-lookback comparisons. Empty groups have no score.

Rising means a positive latest hourly change. High means an origin at or above the training 90th percentile of 74.951 m, solely for subgroup analysis. Rising counts are 240/178/112/68/28 and direct skill is +7.1/+2.7/+3.8/+7.7/-0.35 percent. High counts are 37/23/15/5/5 with skill +2.6/-3.2/+12.6/+18.0/+39.0 percent. The five-pair tails are too small for reliable conclusions.

## Decision replay

Each eligible origin starts an isolated 12-step historical workflow, with the restrictive NORMAL policy as an explicit initialization only. The archived CSV is clipped at each clock tick. Earlier raw readings support the existing QC and quality window. Every level and timestamp is checked against the model input. Forecasts and future levels never enter the policy workflow. Temporary audits and state records are separate from live operations.

All 68 origin checks had acceptable recent gauge QC, degraded evidence verification, low confidence and indeterminate risk. There are no configured real warning levels or independent corroboration. Historical rainfall used for modeling does not establish the weather evidence required by the risk engine. No transition to ALERT, EMERGENCY, RECOVERY or confirmed NORMAL was supported. Reading the river was permitted in replay. Advisory preparation failed the evidence gate and evacuation and emergency requests failed the state gate. No action ran.

## Reproduce

From the project root in PowerShell, with the original artifacts and CWC files in place, run the following. Training writes only the research directory. Restart the project after training.

~~~powershell
$py = 'D:\UpperAnicutForecastEnv\Scripts\python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '2'
& $py -m src.rolling_forecast
& $py -m src.matched_windows
& $py -m src.replay_audit
& $py -m pytest -q
.\start_project.ps1 -NoBrowser
Set-Location frontend
npm.cmd run build
npm.cmd test
node verify-forecast.mjs
~~~

Open http://127.0.0.1:5173/ and select Historical Forecast Evaluation. The original API predictions field remains available. The research object contains fresh direct predictions and matched metrics. The decision_support object contains the isolated hourly evaluations. The model, loss histories, predictions, audit, matched comparisons and decision counts reside in outputs/river_lstm/rolling_final. The React integration proof is outputs/rolling_frontend_evidence.json.
