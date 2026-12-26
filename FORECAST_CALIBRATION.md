# Forecast uncertainty audit

The model is frozen. Errors and widths below are in centimetres. A uses historical rain, B masks both gauges. Absolute errors use the same prediction origins within each horizon. The nominal target is 90%. All results are diagnostics. Operational intervals remain unavailable.

Validation split at 2025-04-11T08:00:00+05:30. Initial residuals require targets before this cut. Selection origins start 11 hours later. Select by minimum mean interval score on validation alone, requiring at least 30 scored origins. Score = width + 20 times the amount outside the interval. Freeze the selection before retrospective testing. All alternatives are shown to expose sensitivity.
Fixed uses all previously completed calibration residuals with a finite-sample absolute-error rank ceil(0.9 × (n+1)). Rolling uses up to 80 latest matured errors. Regime uses preceding-hour rise versus other with at least 40 matching scores, otherwise rolling. Scaled normalizes rolling errors by trailing six-level standard deviation (floor 0.005 m) and rescales at issue. Minimum history 20 for each estimate. Test updates use earlier test targets strictly before the new forecast origin. No test labels enter method selection. Online updates are part of the predefined algorithms.
Fixed quantiles would require exchangeable errors for standard conformal coverage. Serially overlapping targets, missing periods and shifting hydrology violate that assumption. Rolling methods assume locally representative errors. No formal coverage guarantee applies.

| Case | Lead h | Method | Validation N / coverage % / width | Test N / coverage % / width | Selected |
|---|---:|---|---|---|---|
|A|1|Fixed|170 / 90.59 / 2.611|489 / 49.28 / 2.474|No|
|A|1|Rolling|170 / 85.88 / 2.008|489 / 89.78 / 8.662|No|
|A|1|Regime|170 / 89.41 / 2.444|489 / 78.32 / 5.829|No|
|A|1|Scaled|170 / 91.76 / 3.116|489 / 89.37 / 11.146|Yes|
|A|3|Fixed|133 / 92.48 / 5.858|388 / 43.56 / 4.549|No|
|A|3|Rolling|133 / 84.96 / 3.010|388 / 89.43 / 15.365|No|
|A|3|Regime|133 / 91.73 / 4.665|388 / 75.52 / 10.854|No|
|A|3|Scaled|133 / 89.47 / 4.705|388 / 88.40 / 22.647|Yes|
|A|6|Fixed|87 / 93.10 / 7.779|270 / 50.00 / 6.800|No|
|A|6|Rolling|87 / 90.80 / 6.337|270 / 85.93 / 17.772|No|
|A|6|Regime|87 / 91.95 / 6.856|270 / 69.63 / 11.729|No|
|A|6|Scaled|87 / 97.70 / 8.281|270 / 83.70 / 27.520|Yes|
|A|12|Fixed|41 / 95.12 / 6.784|155 / 52.90 / 6.457|No|
|A|12|Rolling|41 / 95.12 / 6.981|155 / 79.35 / 12.502|No|
|A|12|Regime|41 / 95.12 / 8.738|155 / 65.81 / 10.033|No|
|A|12|Scaled|41 / 97.56 / 7.905|155 / 80.65 / 20.508|Yes|
|A|24|Fixed|11 / 100.00 / 10.511|68 / 54.41 / 8.371|No|
|A|24|Rolling|11 / 100.00 / 10.511|68 / 70.59 / 11.638|No|
|A|24|Regime|11 / 100.00 / 10.511|68 / 70.59 / 11.332|No|
|A|24|Scaled|11 / 100.00 / 3.780|68 / 89.71 / 18.384|No|
|B|1|Fixed|170 / 90.59 / 2.603|489 / 49.69 / 2.474|No|
|B|1|Rolling|170 / 85.88 / 2.007|489 / 89.78 / 8.533|No|
|B|1|Regime|170 / 89.41 / 2.449|489 / 78.12 / 5.849|No|
|B|1|Scaled|170 / 91.76 / 3.126|489 / 89.57 / 10.935|Yes|
|B|3|Fixed|133 / 92.48 / 5.858|388 / 44.07 / 4.549|No|
|B|3|Rolling|133 / 87.97 / 3.019|388 / 89.43 / 15.363|No|
|B|3|Regime|133 / 91.73 / 4.655|388 / 75.52 / 10.954|No|
|B|3|Scaled|133 / 91.73 / 4.751|388 / 88.40 / 22.676|Yes|
|B|6|Fixed|87 / 93.10 / 7.704|270 / 47.04 / 6.542|No|
|B|6|Rolling|87 / 90.80 / 6.262|270 / 85.93 / 17.815|No|
|B|6|Regime|87 / 91.95 / 6.809|270 / 68.89 / 11.685|No|
|B|6|Scaled|87 / 97.70 / 8.059|270 / 83.33 / 28.207|Yes|
|B|12|Fixed|41 / 95.12 / 6.784|155 / 49.03 / 5.890|No|
|B|12|Rolling|41 / 95.12 / 7.306|155 / 78.71 / 12.863|No|
|B|12|Regime|41 / 95.12 / 8.875|155 / 66.45 / 10.091|No|
|B|12|Scaled|41 / 97.56 / 7.932|155 / 80.00 / 20.693|Yes|
|B|24|Fixed|11 / 100.00 / 10.618|68 / 54.41 / 8.515|No|
|B|24|Rolling|11 / 100.00 / 10.618|68 / 70.59 / 11.379|No|
|B|24|Regime|11 / 100.00 / 10.618|68 / 67.65 / 11.185|No|
|B|24|Scaled|11 / 100.00 / 3.891|68 / 91.18 / 18.257|No|

## Original interval failure

The original calibration used only the late validation segment. The table compares that segment with test outcomes. Volatility is the median trailing six-hour level standard deviation with a 0.5 cm floor.

| Lead | Calibration N | MAE | Test N | MAE | Original coverage % | Width | Calibration volatility | Test volatility |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|1|170|0.491|489|1.855|49.28|2.474|0.500|1.870|
|3|133|1.119|388|3.538|35.57|3.752|0.500|1.788|
|6|87|1.380|270|4.453|40.37|5.525|0.500|1.658|
|12|41|1.561|155|4.315|46.45|5.139|0.500|1.562|
|24|11|0.823|68|4.067|20.59|2.400|0.500|2.706|

The historical quantiles are too narrow for the larger test residuals. Sparse long-lead windows, serial dependence and different river variability make the effective sample smaller still. The archive cannot establish a single physical cause. The most recent forecast is never assigned a calibrated interval from these experiments.
