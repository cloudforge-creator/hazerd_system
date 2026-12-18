"""Typed, immutable policy snapshots for one decision cycle.

config.py remains the source of default values and the compatibility surface for
existing dashboard, training and deployment code. Runtime edits and snapshots
share CONFIG_LOCK, so a decision cannot see half of an approved threshold edit.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, fields
from threading import RLock
from typing import Mapping

from src import config

CONFIG_LOCK = RLock()


def _finite(value: object) -> bool:
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))
    except OverflowError:
        return False


@dataclass(frozen=True)
class ModelWeights:
    """Named, immutable CNN / Random Forest / LSTM weights.

    Zero disables a slot. The engine normalizes only available positive weights,
    so the configured weights need not add up to one.
    """

    cnn: float
    rf: float
    lstm: float

    def __post_init__(self) -> None:
        if any(not _finite(value) or value < 0 for value in (self.cnn, self.rf, self.lstm)):
            raise ValueError("model weights must be finite and non-negative")
        if not math.isfinite(sum((self.cnn, self.rf, self.lstm))):
            raise ValueError("model weight sum must be finite")

    @classmethod
    def from_mapping(cls, values: Mapping[str, float]) -> ModelWeights:
        if set(values) - {"cnn", "rf", "lstm"}:
            raise ValueError("unknown model weight name")
        return cls(values.get("cnn", 0.0), values.get("rf", 0.0), values.get("lstm", 0.0))


@dataclass(frozen=True)
class DecisionSettings:
    """Policy values used by physical rules, guarded fusion and forecasting.

    Default snapshots are captured fresh for each decision; an explicitly
    injected snapshot stays fixed and allows isolated tests/experiments.
    Values are validated for software consistency, not physical calibration.
    """

    gas_safe_max: int
    gas_critical: int
    gas_critical_consec: int
    temp_safe_max: float
    temp_critical: float
    temp_rate_critical: float
    rate_window_s: float
    warning_threshold: float
    critical_threshold: float
    fire_prob_override: float
    cnn_solo_max_score: float
    cnn_corroboration_min: float
    corroboration_min: float
    corroboration_bonus: float
    clear_cycles: int
    fault_cycles_limit: int
    forecast_window_s: float
    forecast_horizon_s: float
    forecast_min_slope: float
    ml_solo_max_score: float
    trend_early_consec: int
    model_weights: ModelWeights

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "model_weights":
                if not isinstance(value, ModelWeights):
                    raise ValueError("model_weights must be a ModelWeights instance")
            elif not _finite(value):
                raise ValueError(f"{f.name} must be finite and numeric")
        for name in ("gas_safe_max", "gas_critical", "gas_critical_consec", "clear_cycles",
                     "fault_cycles_limit", "trend_early_consec"):
            if not isinstance(getattr(self, name), int):
                raise ValueError(f"{name} must be an integer")
        if not 0 <= self.gas_safe_max < self.gas_critical <= 1023:
            raise ValueError("gas bounds must be ordered within the 10-bit ADC range")
        if not self.temp_safe_max < self.temp_critical:
            raise ValueError("temperature bounds must be ordered")
        if not (0.05 <= self.warning_threshold <= 0.95 and 0.10 <= self.critical_threshold <= 1.0
                and self.warning_threshold < self.critical_threshold):
            raise ValueError("risk thresholds must satisfy dashboard bounds and warning < critical")
        for name in ("fire_prob_override", "cnn_solo_max_score", "cnn_corroboration_min",
                     "corroboration_min", "corroboration_bonus", "ml_solo_max_score"):
            if not 0 <= getattr(self, name) <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        for name in ("gas_critical_consec", "temp_rate_critical", "rate_window_s", "clear_cycles",
                     "fault_cycles_limit", "forecast_window_s", "forecast_horizon_s", "trend_early_consec"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.forecast_min_slope < 0:
            raise ValueError("forecast_min_slope must be non-negative")

    @classmethod
    def capture(cls) -> DecisionSettings:
        """Copy all policy values under the same lock as dashboard updates."""
        with CONFIG_LOCK:
            values = {f.name: getattr(config, f.name.upper()) for f in fields(cls)
                      if f.name != "model_weights"}
            return cls(**values, model_weights=ModelWeights.from_mapping(config.MODEL_WEIGHTS))
