"""Forecast API adapter for the CWC Upper Anicut LSTM.

Persistence remains only as an evaluation baseline. No alternate model is
selected or published. Inputs must come from hydro_analysis QC acceptance.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any

from src.river_lstm_forecast import HORIZONS, MODEL_VERSION, WINDOW, evaluate as _evaluate, forecast_now as _forecast_now, public as _public

HORIZONS_HOURS = HORIZONS
WINDOW_HOURS = WINDOW
MAX_INPUT_AGE_HOURS = 3.0
MODEL_LABEL = "MODEL PREDICTION"
BASELINE = "persistence"
LSTM_MODEL = "lstm"


def evaluate(accepted: list[dict[str, Any]], station_id: str,
             horizons: tuple[int, ...] = HORIZONS_HOURS) -> dict[str, Any]:
    """Evaluation report from the persisted CWC LSTM; no synthetic fallback."""
    if tuple(horizons) != HORIZONS_HOURS:
        raise ValueError(f"LSTM evaluation supports horizons {HORIZONS_HOURS}")
    result = _evaluate(accepted, station_id)
    # Keep the old frontend/API contract shape while naming only LSTM and baseline.
    for horizon in result.get("horizons", []):
        horizon.setdefault("selected_model", LSTM_MODEL)
    return result


def forecast_now(evaluation: dict[str, Any], accepted: list[dict[str, Any]],
                 now: datetime, max_input_age_hours: float = MAX_INPUT_AGE_HOURS) -> list[dict[str, Any]]:
    return _forecast_now(evaluation, accepted, now, max_input_age_hours)


def public(evaluation: dict[str, Any]) -> dict[str, Any]:
    return _public(evaluation)


def main(argv: list[str] | None = None) -> int:
    from src.hydro_analysis import load_analysis_inputs
    parser = argparse.ArgumentParser(description="Inspect trained CWC Upper Anicut LSTM validation metrics.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    inputs = load_analysis_inputs(); station = inputs["primary"]
    result = evaluate(inputs["qc"][station][0], station)
    if args.json:
        print(json.dumps(public(result), indent=2, default=str)); return 0
    print(f"{MODEL_LABEL}: {station}; model={MODEL_VERSION}")
    print(f"QC-accepted readings: {result['data'].get('accepted_readings')} | continuous hourly samples: {result['data'].get('continuous_hourly_samples')}")
    for h in result["horizons"]:
        print(f"+{h['horizon_hours']}h: {h['validation_status']} — {h.get('reason')}")
        for split in ("validation", "test"):
            for name, metrics in h.get("models", {}).items():
                m=metrics.get(split,{})
                if m.get("samples"):
                    print(f"  {split} {name}: MAE={m.get('mae_m'):.4f} RMSE={m.get('rmse_m'):.4f} R2={m.get('r2')} bias={m.get('bias_m'):.4f} skill={m.get('skill_vs_persistence')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
