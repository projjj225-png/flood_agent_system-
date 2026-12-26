# Upper Anicut data quality

CWC-labelled Cauvery telemetry, Tamil Nadu. Raw file SHA-256 `e0ae1026357ea56ab3d1c28fd4f30a9619b713126d84bf7ed9238e54ae0824d6` matches the station manifest.
Station rows 25453. Distinct parsed observations before level QC 25374. Rejected by level QC 12288. Accepted 13086.
Parser counts `{"usable_rows": 25374, "unparseable_timestamps": 0, "non_numeric_levels": 79, "duplicate_rows_removed": 0, "conflicting_timestamps_dropped": 0}`.
Level QC counts `{"rejected_negative": 0, "rejected_placeholder": 4059, "rejected_out_of_range": 7459, "rejected_spike": 636, "rejected_stuck": 134}`.
Raw range 1.001 to 1070.878 m. Accepted range 71.073 to 79.877 m.

| Year | Parsed | Accepted | Missing raw clock hours | Hours without accepted data | Off-hour timestamps |
|---|---:|---:|---:|---:|---:|
|2021|2922|579|5859|8181|821|
|2022|3925|208|4838|8552|5|
|2023|7330|6070|1433|2693|3|
|2024|6177|2601|2608|6183|2|
|2025|5020|3628|3744|5134|6|

Accepted series has 2653 runs, 2643 gaps over one hour and 1091 over three hours. Longest run 160 hours. Largest interval 5556.0 hours.
Calendar counts include uncovered year boundaries. Forecasts require exact one-hour steps, including consistent minute offsets. No interpolation or synthetic data.
The registry checks station identity and coordinates (10.88861111 N, 78.58 E). The manifest reports consistent zero-gauge RL 72.6000 m. The level datum is unstated and IST is assumed. No gauge offset was applied. The original download chain and instrument calibration are unverified.
Existing prototype QC excludes 72.000 m placeholders and values outside 70–80 m, checks 1 m deviations from recent preceding readings and removes the tail of constant runs exceeding six hours. These rules can discard genuine extremes or quiet conditions. Rules were developed with knowledge of this archive.
Rainfall uses the two local CWC archives. Only unique, finite nonnegative measurements at matching timestamps qualify. Availability at historical issue time cannot be independently reconstructed.

Reserved NWDP snapshot upper_anicut_live_20261224T065447Z.csv contains 1937 distinct station timestamps spanning 2026-01-01T05:00:00+05:30 to 2026-09-01T05:00:00+05:30. Snapshot files overlap, so counts are not summed. This availability check uses no 2026 labels for training, selection, interval fitting or scoring.
