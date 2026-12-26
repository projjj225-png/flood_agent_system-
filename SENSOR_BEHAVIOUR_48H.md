# Upper Anicut · 48-hour sensor diagnostics

22 December 20:00 to 24 December 20:00 IST, 2026. The original trace is a read-only SQLite snapshot. Updated traces are accelerated research runs over the same timestamps. They are not two days of live collection. The LSTM was neither changed nor used by the generator.

## Original input audit

| Hour IST | Level m | SQLite origin |
|---|---:|---|
|09:00|74.900|SIMULATED_REPLAY|
|10:00|74.914|SIMULATED_REPLAY|
|11:00|74.908|SIMULATED_REPLAY|
|12:00|74.900|SIMULATED_REPLAY|
|13:00|74.914|SIMULATED_SENSOR|
|14:00|74.907|SIMULATED_SENSOR|
|15:00|74.900|SIMULATED_REPLAY|
|16:00|74.914|SIMULATED_REPLAY|
|17:00|74.907|SIMULATED_REPLAY|
|18:00|74.900|SIMULATED_REPLAY|
|19:00|74.914|SIMULATED_REPLAY|
|20:00|74.906|SIMULATED_SENSOR|

The 09:00–12:00 inputs came from a 65-slot gap (06:45–12:05), 15:00–18:00 from a 47-slot gap (14:30–18:20), and 19:00 from a 15-slot gap (18:30–19:40). No collection took place in those slots. Legacy records cannot distinguish shutdown, sleep and process failure. UTC storage aligns :30 UTC with the IST hour. No rounding or time-zone error explains the nine repairs.
The longest constant run in the original trace comprises 176 five-minute seed values from 22 Dec 22:10 to 23 Dec 12:45. Seed initialization, slow seasonal movement and millimetre rounding can produce a plateau. Earlier generator versions are not recorded on these rows, so the precise original seed equation cannot be recovered from them.
The previous noise update added 0.0015 × sin(epoch seconds / 1703) to 0.93 × the last noise. The 178.34-minute period repeated under dry forcing in both collected and reconstructed rows. It did not use random seeds. The original seed, replay and observation records remain intact.

## Matched cadence

All summary rows use 49 hourly points spanning 48 hours. Changes are per hour. ACF is lag-one Pearson correlation. The real reference takes all disjoint 49-point blocks within each continuous November–January run, using existing Upper Anicut CWC QC without interpolation. These are seasonal comparisons, not rain-matched pairs. The archive does not measure five-minute volatility.

| Trace | SD cm | Range cm | Median absolute change cm/h | Max absolute change cm/h | Level ACF | Change ACF | Unchanged % |
|---|---:|---:|---:|---:|---:|---:|---:|
|Legacy mixed synthetic history|0.398|1.700|0.200|1.400|-0.399|-0.538|45.833|
|CWC 2023-01-11 22:00|3.237|12.300|0.400|2.200|0.956|0.644|8.333|
|CWC 2023-01-13 23:00|3.167|13.500|0.950|5.400|0.877|0.711|4.167|
|CWC 2023-01-25 05:00|4.929|17.500|1.500|3.700|0.942|0.728|2.083|
|CWC 2023-11-30 21:00|3.338|12.700|0.800|4.700|0.935|0.401|4.167|
|CWC 2025-11-15 05:00|5.281|22.900|1.750|5.300|0.916|0.622|0.000|
|CWC median of 5 blocks|3.338|13.500|0.950|4.700|0.935|0.644|4.167|
|Dry run, seed 42|1.425|5.900|0.600|1.800|0.865|0.325|4.167|
|Controlled rain, seed 42|9.615|31.400|0.800|9.400|0.969|0.813|4.167|
|Median of 100 dry runs|2.445|8.800|0.550|2.000|0.940|0.501|4.167|

Across 731 consecutive December pairs, median absolute change was 0.70 cm/h, P95 6.20 and P99 12.86. Dry-run maximum five-minute step was 0.30 cm.
The controlled 5 mm/h pulse at hours 12–15 reached a maximum difference of 27.30 cm above the paired dry trajectory at hour 17.33. The final difference was 4.00 cm. These values test lag and drainage, not forecast skill.

## Assumptions and limits

Seasonal equilibrium interpolates the existing monthly Upper Anicut medians. The earlier CWC study supplies the seasonal pattern. The fluctuation scale is guided by December hourly increments. This is a stochastic reservoir model, not a calibrated discharge or dam-operation model.
At each five-minute tick the weighted rain rate is 45% current, 25% one-hour, 20% three-hour and 10% six-hour means. The antecedent rate averages 12- and 24-hour means. Open-Meteo timestamps and expiry are checked. Rain is provider data, not a local rain gauge. Fast and slow stores have two- and twelve-hour response times. Without fresh forcing the existing stores drain and no rainfall is recorded as observed. Initialization and replay have no retrospective weather input.
The target adds 0.17 m per fast-store unit and 0.08 m per slow-store unit, capped together at 2.4 m, plus eight hours times the configured upstream release rate when that scenario is enabled. Relaxation takes four hours up and fifteen hours down. Correlated background velocity and sensor offsets follow Gaussian first-order processes. Persisted PCG64 state continues across restarts. Nominal caps are applied before millimetre rounding. The existing 72 m placeholder guard remains in effect.
Configuration in config/continuous.json — {"velocity_sd_m_per_hour": 0.0105, "velocity_memory_hours": 1.5, "sensor_sd_m": 0.0012, "sensor_memory_hours": 0.35, "max_rise_m_per_hour": 0.12, "max_fall_m_per_hour": 0.1, "rise_hours": 4, "recession_hours": 15}.
All five-minute keys are UTC instants with an IST view (readings_ist). Source and actual attempt time are recorded. A gap logged in sensor_gaps is not evidence that the computer was powered on. Collection needs an active backend and awake computer. Existing rows age out of the 48-hour chart naturally.
Any initialized or replayed input suppresses confident direction wording. One to three such hours reduce quality, four or more mark it low. This is a descriptive provenance rule, not a statistical probability. The model, preprocessing, raw outputs and authorization policy are untouched.
Reproduce with python -m src.sensor_diagnostics. The report reads the preserved original period, and runs controlled seeds 0–99. No synthetic data enters the historical validation scores.

## Collection verification · 24 December 2026

An isolated accelerated integration run submitted 577 five-minute ticks, including both endpoints of 48 hours. It used the research weather fixture and seed 42. A second request at every timestamp generated zero duplicates. The sensor was reopened at tick 288, with identical persisted random state. The final history held 577 collected synthetic readings, zero missing, zero reconstructed and zero initialization rows. Actual LSTM inference ran with 12 collected hourly inputs, shape [1, 12, 9]. These test observations were kept outside the running project database.

The running scheduler collected 74.904 m at 20:15 IST after 74.903 m at 20:10. The provider reported zero accumulated precipitation over the preceding 24 hours. A second backend restart within the same time slot preserved the complete checkpoint byte for byte and the same 864 reading rows. The live forecast remained anchored to 20:00 with three collected and nine reconstructed inputs. If each subsequent hourly reading is collected, the final repaired input (19:00) leaves the 12-hour window at 07:00 IST on 25 December.

The full Python suite passed 1,044 tests. The frontend passed 106 tests, the production build and all ten page rendering checks. The release test checks the effect of the immediate five-minute step separately from a sustained three-hour release. Restart, missed-slot repair, downstream failure recovery, duplicate suppression and unchanged LSTM outputs with reduced provenance confidence were verified.
