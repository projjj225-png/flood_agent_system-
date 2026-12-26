# Upper Anicut · direct residual LSTM validation

Keep the deployed checkpoint. The new candidate's small average gain is insufficient evidence for replacement. Directional reliability, high-water behavior and interval calibration remain concerns.

## Evidence and chronology

13,086 accepted readings from 25,453 Upper Anicut station rows. See [data quality](DATA_QUALITY_REPORT.md). All times IST.
- Train — 2021-01-21 10:30 to 2024-11-12 03:00
- Validation — 2024-11-12 06:00 to 2025-06-25 16:00
- Test — 2025-06-25 17:00 to 2025-12-30 05:00

Training fit origins (2696) — 2021-02-13 14:30 to 2023-09-11 07:00. Internal early stopping origins (466) — 2023-09-12 23:00 to 2024-11-08 22:00. Fitted targets stop at 2023-09-12T11:00:00+05:30.
Candidate selection used the first 55% of validation origins with targets before 2025-04-11T08:00:00+05:30. Calibration windows begin no earlier than this boundary. Test results are retrospective because the project previously inspected this period. The 2026 NWDP archive remains unscored here. A separate station and datum audit is needed before any prospective use.
Chronological partitions use 70/15/15% of accepted observations. The model stays fixed as the origin advances. Each sample requires 12 consecutive measurements through the origin and uninterrupted observations through its target. Inputs and targets stay inside their partition. This complete-case design favors better observed periods. Later origins can use newly observed levels. Overlapping outcomes are dependent.

## Model and preprocessing

Checkpoint `outputs/river_lstm/rolling_final/LSTM_12.pt` · SHA-256 `1eceaaf9c5014c22f3db9198d4eee8ecc658a1aec89d72f31059e2e506bd3758`.
The production model in src/gauge_inference.py calls the same features function as src/rolling_forecast.py. The first five channels come from measured river levels. Each row at time t has these nine features in order.
1. River level in metres.
2. Change from the preceding level in metres, zero at the window start.
3. Level minus the mean of up to six levels through t.
4. Population standard deviation over those same levels.
5. Change from the first level in this window.
6. Natural log of one plus Upper Anicut rain in mm.
7. Natural log of one plus Musiri rain in mm.
8. Upper Anicut rain availability, one when measured.
9. Musiri rain availability, one when measured.

Missing rain uses zero in the transformed channel and zero in its mask. No forecast rainfall or subsequent river levels enter the features. Archived rainfall has measurement timestamps but no independently verified publication times. Synthetic inference masks both gauges. Newly acquired river observations without paired rainfall do the same. No synthetic data entered these scores.
The saved per-channel means and population standard deviations reproduced from the fit windows alone (scale floor 0.001). Standardized values are clipped to ±10. Production predictions were checked against offline outputs every 25th test origin within 0.0001 cm. The historical archive uses additional stuck-run screening. The live provider has a separate eligibility check, so accepted observations can differ even though model transforms match.
One batch-first LSTM layer with 9 inputs and 12 hidden units. Last hidden output → dropout 0.15 → linear layer with five direct centimetre changes. Shape [1,12,9] → [1,5]. Add each residual divided by 100 to the final level. No recursive feedback. Evaluation disables dropout and gradients.
Original training used AdamW, learning rate 0.003, weight decay 0.01, gradient norm limit 1, masked smooth L1 loss, seed 42, up to 24 epochs and patience 4. Epoch 23 selected. The dashboard uses the original saved loss history.

## Matched test results

Persistence holds the origin level. The moving average holds the last six-hour mean. Trend adds the six-hour least-squares slope times lead to the origin level. All five methods use exactly the same origins per lead. MAE gain = 100 × (1 − model MAE / persistence MAE). Bias and residuals use forecast minus actual. Direction compares the signs of changes from origin with a 0.5 mm deadband. R² uses test target variance. A negative score means the test mean would have smaller squared error.

| Lead h | N | Days | MAE m | MAE cm | RMSE m | RMSE cm | R² | Bias cm | Persistence MAE cm | Gain % | Direction % | 90% coverage % | Width cm |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
|1|489|63|0.01855|1.855|0.02785|2.785|0.9953|0.057|1.967|5.74|57.26|49.28|2.474|
|3|388|52|0.03538|3.538|0.04749|4.749|0.9836|0.466|3.625|2.40|52.58|35.57|3.752|
|6|270|34|0.04453|4.453|0.05669|5.669|0.9640|1.003|4.662|4.49|53.70|40.37|5.525|
|12|155|16|0.04315|4.315|0.05936|5.936|0.9344|0.808|4.872|11.43|63.87|46.45|5.139|
|24|68|7|0.04067|4.067|0.05060|5.060|-0.7207|-0.212|4.931|17.52|75.00|20.59|2.400|

Symmetric nominal 90% intervals use the absolute validation errors at rank ceil(0.90 × (n+1)) separately per method and lead. Calibration counts are 170, 133, 87, 41, 11. Coverage is far below 90%. Serial dependence and distribution shifts prevent coverage guarantees. These are offline diagnostics only.

## Flood-related performance

Regimes use the preceding hourly change. Stable is below 0.5 mm magnitude, rising and falling use either sign outside that range, rapid rise starts at 5 cm/h. High water starts at the training 90th percentile (74.951 m). Realized rise groups by future target for scoring only. Regimes overlap. Empty strata have no scores.

| Lead h | Rising N | LSTM MAE cm | Persistence MAE cm | Direction % | Rapid N | Rapid MAE cm | High N | High MAE cm |
|---|---|---|---|---|---|---|---|---|
|1|240|1.874|2.017|55.42|16|3.889|37|2.291|
|3|178|3.633|3.733|48.88|13|3.177|23|5.677|
|6|112|4.529|4.708|50.00|11|4.667|15|6.834|
|12|68|3.918|4.243|58.82|6|2.801|5|10.481|
|24|28|4.885|4.868|64.29|4|5.580|5|5.763|

The LSTM improves rising MAE through 12 h but slightly loses at 24 h. Rapid rises have very small samples. One-hour rapid-rise MAE exceeds persistence. High-water R² is negative at all five leads. The 24 h scores cover only seven target dates. These results do not establish reliable flood warning performance.
An upward crossing requires an origin below the threshold and a target at or above it. This measures endpoint crossings per forecast, excluding interim peaks. No qualifying crossings occurred at the prototype 75 or 75.6 m thresholds. Recall is undefined and zero recorded misses provide no assurance. At 75 m the LSTM gave three false alarms at 1 h and one at 3 h. False alarm rate is FP/(FP+TN). Precision is undefined without predicted positives. See [crossings](LSTM_CROSSINGS.csv).

## Candidate selection

Six separately saved direct residual models retain the original lag, rate and rolling features. Each window uses its own fit-only scaling, internal stopping split, seed 42, AdamW, at most 30 epochs and patience 5. Eight hidden units use dropout 0.10, learning rate 0.002 and equal loss weights. Twenty units use 0.25, 0.001 and weights [1,1,1,2,2]. Bundled configurations cannot isolate the influence of each hyperparameter. Longer windows lose origins to gaps. Selection requires full validation origin coverage and five supported horizons, then minimizes equally weighted mean MAE.

| Configuration | Selection origins | MAE cm at 1, 3, 6, 12, 24 h | Eligible |
|---|---|---|---|
|candidate_12_8|220|0.735, 1.396, 1.670, 1.996, 2.454|True|
|candidate_12_20|220|0.727, 1.400, 1.692, 2.063, 2.515|True|
|candidate_24_8|96|0.589, 0.894, 1.159, 1.813, 6.797|False|
|candidate_24_20|96|0.612, 0.908, 1.080, 1.763, 6.143|False|
|candidate_48_8|6|0.490, 0.322, —, —, —|False|
|candidate_48_20|6|0.536, 0.337, —, —, —|False|

Selected challenger candidate_12_8. Original selection MAEs in cm were 0.701, 1.403, 1.723, 2.108, 2.479.
Equal-lead mean test MAE in cm — Persistence 4.0114, Moving average 4.3658, Linear trend 10.6074, LSTM 3.6455, Candidate 3.6383.
The original wins 1 h MAE and 1, 12 and 24 h RMSE. The candidate wins MAE at the other leads by small amounts. No independent confirmation or statistical superiority claim. Recalibrate uncertainty and collect additional genuine rising events before considering replacement.

## Reproduction

Run `python -m src.lstm_validation` from the project root. Candidate artifacts and trial histories go to `outputs/river_lstm/validation_candidates`. The original checkpoint is read only. [Overall metrics](MODEL_COMPARISON.csv) · [Regime metrics](LSTM_METRICS.csv) · [Matched predictions](LSTM_PREDICTIONS.csv). Blank cells indicate unsupported quantities.
