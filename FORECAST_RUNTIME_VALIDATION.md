# Frozen checkpoint runtime validation

LSTM_12.pt SHA-256 1eceaaf9c5014c22f3db9198d4eee8ecc658a1aec89d72f31059e2e506bd3758. No retraining. Original split, QC, scaler and clipping. The 2025 test period is retrospective. A keeps available historical rainfall. B masks both sites, C masks Upper Anicut and D masks Musiri. Masking zeros both log rainfall and availability before standardization. All four arms use the same observed river inputs. Rising means preceding hourly change ≥0.5 mm. See [full metrics](RAINFALL_ABLATION.csv). Rain counts in the CSV count available feature-hours before masking, including repeated use in overlapping windows.

| Lead | N | A MAE cm | B | C | D | B minus A cm | Rising N | Rising A | Rising B |
|---|---|---|---|---|---|---|---|---|---|
|1|489|1.8546|1.8453|1.8530|1.8470|-0.0093|240|1.8743|1.8559|
|3|388|3.5381|3.5439|3.5416|3.5397|+0.0058|178|3.6331|3.6388|
|6|270|4.4528|4.4598|4.4524|4.4614|+0.0070|112|4.5289|4.5372|
|12|155|4.3149|4.3422|4.3350|4.3220|+0.0273|68|3.9180|3.9408|
|24|68|4.0671|4.0346|4.0789|4.0223|-0.0326|28|4.8847|4.7894|

Maximum absolute change in all-origin MAE after masking both gauges is 0.0326 cm. Changes have mixed signs. The historical effect cannot establish accuracy on generated river trajectories.

## Sensitivity to sparse rain

These windows have at least one available measurement at either gauge, including recorded zero rainfall. Other windows are unchanged by both masks. The subset is small and overlapping. No conclusion about the hydrological importance of rain follows from a small overall difference.

| Lead | Origins with rain data | A MAE cm | B MAE cm | B minus A cm |
|---|---:|---:|---:|---:|
|1|86|1.8771|1.8243|-0.0527|
|3|61|2.7527|2.7894|+0.0367|
|6|38|4.3824|4.4325|+0.0501|
|12|25|5.5575|5.7265|+0.1690|
|24|12|6.4975|6.3129|-0.1845|

## Quality audit

Upper Anicut, 2021–25 IST. 25453 recorded rows. 43824 calendar hours including the edges, 18404 hours without a timestamp, 0 duplicate timestamps, 840 off-hour records. A :30 timestamp occupies its clock hour but never substitutes for a :00 reading.
79 nonnumeric, 4059 fill values, 7459 outside 70–80 m, 636 sudden anomalies and 134 stuck readings. 13086 accepted. No imputation.
Registry identity verified. Zero incompatible references identified in the fixed station metadata (zero gauge RL 72.6000 m). The export does not explicitly state the measurement datum. Individual reference compatibility is unknown for all rows. No datum corrections were made.

| In-range stratum excluding 72 m fill | N | Spike | Stuck | Rejected % |
|---|---:|---:|---:|---:|
|[70, 74.951)|12421|452|131|4.69|
|[74.951, 80.001)|1435|184|3|13.03|
|[74.951, 75.201)|1327|145|2|11.08|
|[75.201, 80.001)|108|39|1|37.04|

High starts at training P90 (74.951 m). The final two rows subdivide the high group near the historical QC note's 75.2 m upper smooth-run level. This sensitivity check cannot distinguish genuine peaks from faults without independent measurements. High readings have a higher rejection rate, predominantly from the spike rule. Whether legitimate high observations are disproportionately removed remains undetermined. The flags are unchanged.

Each accepted reading inside a chronological partition is a potential origin. Reject an input unless 12 adjacent accepted rows are exactly hourly inside that partition. Extra off-hour rows break continuity. The next row must be one hour after origin. For each remaining input reject the lead if any intervening hour through its target is missing, rejected or outside the partition. Rejections overlap across leads. Training counts precede the internal early-stopping split.

| Partition | Origins | Inputs rejected | Inputs retained | Targets rejected at 1 / 3 / 6 / 12 / 24 h | Retained targets |
|---|---:|---:|---:|---|---|
|train|9160|5839|3321|[147, 398, 727, 1215, 1831]|[3174, 2923, 2594, 2106, 1490]|
|validation|1963|1524|439|[38, 99, 182, 282, 379]|[401, 340, 257, 157, 60]|
|test|1963|1419|544|[55, 156, 274, 389, 476]|[489, 388, 270, 155, 68]|

## Interpretation

A direction is the sign of the numerical residual. The caution threshold is the median absolute error in validation for the matching rainfall scenario and horizon. Movements inside this threshold are directionally uncertain. Above it, report only historical agreement for above-threshold predictions with at least 30 examples. No confidence probability is inferred. Synthetic sensor behavior may differ from masked historical CWC data.
The production forecast is derived from the input observations. It cannot corroborate them or grant emergency authority. Historical, CWC and synthetic outcomes are separate. See [uncertainty audit](FORECAST_CALIBRATION.md). Reproduce with python -m src.forecast_runtime_validation.

## Execution record · 24 December 2026

Equal-weight mean of the five lead MAEs was 3.6455 cm for A, 3.6452 for B, 3.6522 for C and 3.6385 for D. Directional agreement for A versus B at 1, 3, 6, 12 and 24 hours was 57.26 / 57.46%, 52.58 / 52.06%, 53.70 / 53.70%, 63.87 / 63.23% and 75.00 / 73.53%. The unmasked results matched the previous evaluation for all and rising windows. No masking strategy was promoted on these retrospective results.

The running API returned the original checkpoint digest, shape [1,12,9], twelve input IDs and both masks unavailable for rainfall at all twelve synthetic input times. At 20:00 IST the 19:00 synthetic forecast of 74.915745688 m matched the subsequent synthetic 74.906 m reading. Signed error was +0.97457 cm. The new window retained eleven IDs and added the next observation. SQLite contained five targets for the new forecast. One scored synthetic outcome is an accounting check only. An in-memory historical CWC replay from 27 June 2025 at 16:00 IST separately reproduced all five matched errors within 0.000001 m. No genuine new field outcome was verified during this run.

Runtime scores use the latest 100 matched errors per source and lead for the checkpoint. They omit older records lacking the new provenance fields. The source, session, timestamp, unit, station and reference must match. Reconstructed and seeded observations cannot settle forecasts. The full backend suite passed 1,039 tests, the frontend passed 106 tests, and the production build and all ten page rendering checks passed.
