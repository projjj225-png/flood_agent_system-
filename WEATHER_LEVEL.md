# Weather-Based River Level Estimate

The experimental checkpoint is in `outputs/weather_level/weather_direct.pt`. The matching `metrics.json` records source hashes, features, interval widths, sample counts, validation checks and test examples. The original gauge checkpoints are independent.

## Reproduce

From the project root with the existing project environment, run

```powershell
python -m src.weather_level_data
python -m src.train_weather_level
python -m pytest -q tests/test_weather_level.py
```

The downloader reuses complete annual files in `data/weather_level`. Training writes the weather checkpoint, report and a separate seasonal reference file. Restart the research API after training or wait for the in-memory result to expire.

## Sources and timing

- The CWC station registry and existing analysis QC process the raw 2021–2025 telemetry export. Station identity is checked. The project assumes IST and a reduced-level datum. Neither is independently confirmed by the original export.
- [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) supplies hourly ERA5 Seamless weather for Upper Anicut (10.888611, 78.58) and upstream rain at Musiri (10.93805556, 78.44027778). This is one upstream grid point, not a catchment average. Each saved JSON includes the query and retrieval time.
- [Open-Meteo Forecast API](https://open-meteo.com/en/docs) supplies recent and forecast hours. Only timestamps strictly before the current IST hour enter the network. Forecast values are discarded. Historical reanalysis can include retrospective revisions, so this is a hindcast study, not a reconstruction of weather issued in real time.
- Each 24-step sequence uses 95 completed weather hours, including rolling sums of rain over 3, 6, 12, 24, 48 and 72 hours at both sites and total precipitation over those windows at Upper Anicut. Other inputs include local precipitation, temperature, humidity, 0–7 cm soil moisture and cyclic time features. Rain inputs use log1p. Scaling is learned on training sequences. No observed or predicted river level enters the network.
- The LSTM has 24 hidden units and six simultaneous outputs. The masked loss uses only exact, QC-accepted target timestamps. No missing levels are filled. Of 13,086 QC-accepted levels, 12,976 aligned at the origin. 110 off-hour levels were excluded.
- Training used 2021–2023 and a fixed 20 epochs. Validation and nominal 90% absolute-error calibration used 2024. Testing used 2025. Targets cannot cross into a later partition. Overlapping hourly windows are dependent, so coverage is empirical and carries no guarantee for future conditions.

## Results

Mean MAE across the six leads in metres

| Method | 2024 | 2025 |
|---|---:|---:|
| Weather LSTM | 0.595 | 0.319 |
| Training month median | 0.527 | 0.374 |
| Weather-only ridge | 1.031 | 1.201 |
| Same LSTM with weather held at training means | 0.524 | 0.229 |

The last comparison removes all weather variation at inference while preserving calendar inputs. It is a diagnostic, not a separately fitted model. Both years show lower errors when weather variation is removed. Reservoir operations, upstream flows and gate releases are absent. A positive R² alone does not establish weather skill. The nominal 90% intervals span about 5.5–5.6 m, so high test coverage does not imply precise estimates.

## Research display

Open the River Forecasting page. The blue points are hourly estimates recalculated from past weather. Orange points are direct forecasts from the latest hourly origin. The dashed vertical marker indicates current time, which can be later than the hourly origin. Changes use the unrounded origin estimate. Stable means a change within 0.1 cm. Measured CWC levels and the historical gauge model remain in separate expandable sections.

The skill screen still requires positive R² at all leads and lower mean MAE than every comparator on both validation and test periods. The model fails this screen. The new experiment explicitly displays calculated results with that limitation recorded under diagnostics. Because the 2025 test results were inspected before this feature revision, a fresh untouched period is needed to validate any improvement.

The browser polls GET /dashboard/weather-level every minute while River Forecasting is open. The server rechecks inputs every five minutes on demand or at the next IST hour and retries every minute while using fallback. WEATHER_LSTM requires valid weather, matching checkpoint and features, finite predictions and matching uncertainty metadata. The method, validation result and operational flags are independent.

When weather or model loading fails, SEASONAL_MEDIAN uses outputs/weather_level/seasonal_levels.json, derived from the 2021–2025 QC archive. For each target it takes the median at the same IST hour within ±7 calendar days, expanding to ±15, ±30 or ±45 days to obtain at least ten readings across two or more years. Dates wrap across New Year and align on a leap-year calendar. It excludes observations at or after the earlier of the origin and target. No LSTM uncertainty interval is assigned to the fallback. Missing support returns UNAVAILABLE. Neither method writes to the evidence, risk, state or authorization workflows.
