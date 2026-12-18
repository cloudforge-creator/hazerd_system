"""Admin-editable thresholds (WBS 6.2.3, 8.5). Validated, persisted, audited."""
from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from threading import RLock
from typing import TYPE_CHECKING

from src import config
from src.settings import CONFIG_LOCK

if TYPE_CHECKING:
    from src.response import ResponseManager

Numeric = int | float
Values = dict[str, Numeric]
Changes = dict[str, tuple[Numeric, Numeric]]
# Serialize competing edits/persistence separately from the decision snapshot lock.
_UPDATE_LOCK = RLock()

# name: (type, min, max, description)
TUNABLES: dict[str, tuple[type[int] | type[float], Numeric, Numeric, str]] = {
    "WARNING_THRESHOLD": (float, 0.05, 0.95, "Fused risk score that raises WARNING"),
    "CRITICAL_THRESHOLD": (float, 0.10, 1.00, "Fused risk score that raises CRITICAL (relay shutdown)"),
    "GAS_SAFE_MAX": (int, 0, 1000, "Gas ADC value at/below which the gas score is 0"),
    "GAS_CRITICAL": (int, 1, 1023, "Gas ADC value at/above which the gas score is 1"),
    "TEMP_SAFE_MAX": (float, 0.0, 100.0, "Temperature (C) at/below which the temperature score is 0"),
    "TEMP_CRITICAL": (float, 1.0, 120.0, "Temperature (C) at/above which the temperature score is 1"),
    "TEMP_RATE_CRITICAL": (float, 0.1, 20.0, "Rise rate (C/s) that gives rate score 1"),
    "FIRE_PROB_OVERRIDE": (float, 0.5, 1.0, "CNN fire probability threshold; CRITICAL override also requires independent gas, temperature or flame evidence"),
    "CLEAR_CYCLES": (int, 1, 120, "Calm cycles needed before the alert level drops"),
    "NOTIFY_COOLDOWN_S": (float, 0.0, 3600.0, "Minimum seconds between repeated notifications"),
    "EMERGENCY_COOLDOWN_S": (float, 0.0, 600.0, "Minimum seconds between repeated EMERGENCY (person in hazard zone) notifications"),
    "CORROBORATION_BONUS": (float, 0.0, 0.5, "Risk added for each extra independent sensor that agrees"),
    "CORROBORATION_MIN": (float, 0.05, 0.9, "A sensor score above this counts as 'agreeing'"),
    "FAULT_CYCLES_LIMIT": (int, 2, 120, "Consecutive faulty cycles before a sensor-fault WARNING"),
    "FACE_MATCH_THRESHOLD": (float, 0.2, 0.9, "Face similarity needed to name a person (higher = fewer wrong names, more 'Unknown')"),
    "FACE_MATCH_MARGIN": (float, 0.0, 0.3, "Best face match must beat the runner-up by this much"),
    "FACE_MIN_SIZE_PX": (int, 30, 300, "Faces narrower than this are tracked but not identified"),
    "PERSON_TRACK_MAX_MISSED": (int, 1, 60, "Frames a person's track survives without a detection"),
}
_ORIGINAL = {k: getattr(config, k) for k in TUNABLES}


def current() -> Values:
    """Return an independent snapshot of dashboard-editable settings."""
    with CONFIG_LOCK:
        return {k: getattr(config, k) for k in TUNABLES}


def validate(values: object) -> tuple[Values, list[str]]:
    """Parse only known numeric fields, then validate merged cross-field constraints.

    Reject JSON booleans, fractional integer fields, NaN/Infinity and malformed
    top-level JSON instead of truncating values or allowing a parsing exception.
    """
    if not isinstance(values, Mapping):
        return {}, ["settings must be a JSON object"]
    clean: Values = {}
    errors: list[str] = []
    for k, raw in values.items():
        if k not in TUNABLES:
            errors.append(f"{k}: unknown setting")
            continue
        typ, lo, hi, _ = TUNABLES[k]
        try:
            if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
                raise ValueError
            number = Decimal(str(raw))
            if not number.is_finite() or (typ is int and number != number.to_integral_value()):
                raise ValueError
            # Compare before conversion, so enormous inputs cannot overflow int/float conversion.
            if not Decimal(str(lo)) <= number <= Decimal(str(hi)):
                errors.append(f"{k}: must be between {lo} and {hi}")
                continue
            clean[k] = typ(number)
        except (ValueError, TypeError, InvalidOperation, OverflowError):
            errors.append(f"{k}: must be a finite {typ.__name__}")
    merged = {**current(), **clean}
    if merged["WARNING_THRESHOLD"] >= merged["CRITICAL_THRESHOLD"]:
        errors.append("WARNING_THRESHOLD must be lower than CRITICAL_THRESHOLD")
    if merged["GAS_SAFE_MAX"] >= merged["GAS_CRITICAL"]:
        errors.append("GAS_SAFE_MAX must be lower than GAS_CRITICAL")
    if merged["TEMP_SAFE_MAX"] >= merged["TEMP_CRITICAL"]:
        errors.append("TEMP_SAFE_MAX must be lower than TEMP_CRITICAL")
    return clean, errors


def _write_atomic(path: str, values: Values) -> None:
    """Replace the JSON atomically; keep the prior file if writing fails."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                         prefix=".runtime-config-", suffix=".tmp", delete=False) as f:
            tmp = f.name
            json.dump(values, f, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.unlink(tmp)


def update(values: object, responder: ResponseManager | None = None,
           *, path: str | None = None) -> tuple[Changes, list[str]]:
    """Serialize validation/persistence and publish the edit under the snapshot lock.

    When path is provided, persist the candidate first. A validation or file
    write failure leaves the current in-memory settings and prior file intact.
    """
    with _UPDATE_LOCK:
        clean, errors = validate(values)
        if errors:
            return {}, errors
        before = current()
        changed = {k: (before[k], v) for k, v in clean.items() if before[k] != v}
        # Disk I/O must not hold CONFIG_LOCK: monitoring can keep using the old
        # complete policy while a slow settings write is pending.
        if path is not None and changed:
            try:
                _write_atomic(path, {**before, **clean})
            except OSError as exc:
                return {}, [f"could not save settings: {exc}"]
        with CONFIG_LOCK:
            for k, (_, v) in changed.items():
                setattr(config, k, v)
            if responder is not None and "NOTIFY_COOLDOWN_S" in clean:
                responder.cooldown = clean["NOTIFY_COOLDOWN_S"]
        return changed, []


def apply(clean: Values, responder: ResponseManager | None = None) -> Changes:
    """Compatibility API: apply a valid edit, or raise without partial changes."""
    changed, errors = update(clean, responder)
    if errors:
        raise ValueError("; ".join(errors))
    return changed


def save(path: str) -> None:
    with _UPDATE_LOCK:
        _write_atomic(path, current())


def load_overrides(path: str, responder: ResponseManager | None = None) -> list[str]:
    """Load saved JSON at startup, refusing malformed or invalid files."""
    with _UPDATE_LOCK:
        if not os.path.exists(path):
            return []
        try:
            with open(path, encoding="utf-8-sig") as f:
                values = json.load(f)
        except (OSError, ValueError) as exc:
            return [f"could not read {path}: {exc}"]
        _, errors = update(values, responder)
        if errors:
            return [f"ignored {path}: " + "; ".join(errors)]
        return []


def reset_to_defaults(responder: ResponseManager | None = None) -> None:
    apply(dict(_ORIGINAL), responder)
