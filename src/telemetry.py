"""Versioned offline telemetry files: semantic validation and deterministic capture.

No serial, camera, notification provider, or live database is opened here.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from src import config
from src.decision_engine import Signals
from src.sensor_reader import Reading, validate
from src.settings import CONFIG_LOCK, DecisionSettings, ModelWeights
from src.simulator import SCENARIOS, SimulatedSensorReader

SCHEMA_VERSION = 1
MAX_FRAMES = 10_000
MAX_FILE_BYTES = 32 * 1024 * 1024
SENSOR_FIELDS = ("gas_raw", "temperature", "humidity", "flame")
CSV_FIELDS = ("timestamp", "source", *SENSOR_FIELDS, "faults")
SCHEMA = json.loads(Path(__file__).with_name("telemetry_schema.json").read_text(encoding="utf-8"))
_VALIDATOR = Draft202012Validator(SCHEMA)


def canonical_bytes(value: Any) -> bytes:
    """Stable JSON for digest and comparisons, independent of key ordering."""
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False,
                       ensure_ascii=False) + "\n").encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def read_bounded(path: Path) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(f"input exceeds {MAX_FILE_BYTES} bytes")
    return raw


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    out = {}
    for name, value in pairs:
        if name in out:
            raise ValueError(f"duplicate JSON property: {name}")
        out[name] = value
    return out


def _reject_constant(value: str) -> None:
    raise ValueError(f"nonstandard JSON number: {value}")


def read_json(path: Path) -> Any:
    try:
        return json.loads(read_bounded(path), object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("invalid JSON encoding or nesting") from exc


def write_json(path: Path, value: Any) -> None:
    """Exclusive create: never overwrite a recording, report or user file."""
    # Serialize before creating the output so invalid numbers cannot leave a partial report.
    raw = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False,
                      allow_nan=False) + "\n").encode("utf-8")
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("output exceeds maximum supported file size")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def capture_policy() -> dict:
    with CONFIG_LOCK:
        return {
            "decision": asdict(DecisionSettings.capture()),
            "response": {
                "notify_cooldown_s": config.NOTIFY_COOLDOWN_S,
                "emergency_cooldown_s": config.EMERGENCY_COOLDOWN_S,
            }
        }


def decision_settings(policy: dict) -> DecisionSettings:
    data = dict(policy["decision"])
    data["model_weights"] = ModelWeights(**data["model_weights"])
    return DecisionSettings(**data)


def reading_from(frame: dict) -> Reading:
    raw = dict(frame["reading"])
    raw["faults"] = list(raw["faults"])
    return Reading(**raw)


def signals_from(frame: dict) -> Signals:
    raw = dict(frame["signals"])
    if raw["people_in_hazard"] is not None:
        raw["people_in_hazard"] = list(raw["people_in_hazard"])
    return Signals(**raw)


def as_frame(reading: Reading, signals: Signals | None = None) -> dict:
    return {"reading": asdict(reading), "signals": asdict(signals if signals is not None else Signals())}


def validate_recording(document: Any) -> dict:
    """Validate everything before replay starts, including chronological order."""
    # JSON Schema's number type alone does not reject IEEE non-finite values.
    try:
        canonical_bytes(document)
    except (TypeError, ValueError, OverflowError, UnicodeError, RecursionError) as exc:
        raise ValueError("recording must be finite, serializable JSON") from exc
    error = next(_VALIDATOR.iter_errors(document), None)
    if error is not None:
        location = "/".join(map(str, error.absolute_path)) or "<root>"
        raise ValueError(f"telemetry schema error at {location}: {error.message[:240]}")
    # The policy validator enforces cross-field consistency, not just JSON types.
    decision_settings(document["policy"])
    origin = document["origin"]
    frames = document["frames"]
    if origin["kind"] == "simulation":
        for window in origin["fault_windows"]:
            if not window["start"] < window["stop"] <= len(frames):
                raise ValueError("fault window must be nonempty and within the recording")
    last = None
    for i, frame in enumerate(frames):
        r = reading_from(frame)
        if last is not None and r.timestamp <= last:
            raise ValueError(f"frame {i}: timestamps must be strictly increasing")
        last = r.timestamp
        for name in ("gas_raw", "flame"):
            value = getattr(r, name)
            if value is not None and type(value) is not int:
                raise ValueError(f"frame {i}: {name} must be an integer or null")
        # A complete link dropout is already a canonical fault Reading in the
        # serial/HTTP adapters. Otherwise every missing/out-of-range field must
        # have its canonical diagnostic; never replay an invalid field as healthy.
        complete_dropout = (any(f in r.faults for f in ("link:no_data", "link:stale")) and
                            all(getattr(r, field) is None for field in SENSOR_FIELDS))
        if any(f in r.faults for f in ("link:no_data", "link:stale")) and not complete_dropout:
            raise ValueError(f"frame {i}: link fault must not carry stale sensor values")
        if not complete_dropout and not set(validate(r)) <= set(r.faults):
            raise ValueError(f"frame {i}: missing canonical sensor fault diagnostics")
        if origin["signal_mode"] == "rules" and any(
                value is not None for value in frame["signals"].values()):
            raise ValueError(f"frame {i}: rule-only input must not contain AI/occupancy signals")
    return document


def _synthetic_signals(index: int) -> Signals:
    """Repeatable fixture signals, never an ML accuracy claim or ground truth."""
    return Signals(fire_prob=(index % 11) / 10, ml_hazard=(index % 9) / 10,
                   temp_anomaly=(index % 7) / 10, ml_early_alarm=index % 17 == 1,
                   people_in_hazard=["Demo person"] if index % 13 == 2 else [])


def record_simulation(scenario: str, *, steps: int = 180, seed: int = 42, dt: float = .5,
                      start_timestamp: float = 1000.0, signal_mode: str = "rules",
                      fault_windows: list[dict] | None = None) -> dict:
    if type(steps) is not int or not 1 <= steps <= MAX_FRAMES:
        raise ValueError(f"steps must be between 1 and {MAX_FRAMES}")
    if scenario not in SCENARIOS or signal_mode not in ("rules", "synthetic"):
        raise ValueError("unknown simulation scenario or signal mode")
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError("seed must be a signed 64-bit integer")
    if (type(dt) not in (float, int) or not .001 <= dt <= 60 or
            type(start_timestamp) not in (float, int) or not 0 <= start_timestamp <= 253402300799):
        raise ValueError("invalid virtual timing")
    windows = [dict(w) for w in (fault_windows or [])]
    if len(windows) > 100:
        raise ValueError("too many fault windows")
    for w in windows:
        if (set(w) != {"field", "start", "stop"} or w["field"] not in SENSOR_FIELDS or
                type(w["start"]) is not int or type(w["stop"]) is not int or
                not 0 <= w["start"] < w["stop"] <= steps):
            raise ValueError("fault window must name a sensor and use 0 <= start < stop <= steps")
    policy = capture_policy()
    reader = SimulatedSensorReader(scenario, dt=dt, seed=seed, start_timestamp=start_timestamp)
    frames = []
    for i in range(steps):
        r = reader.read()
        for w in windows:
            if w["start"] <= i < w["stop"]:
                setattr(r, w["field"], None)
                diagnostic = w["field"] + ":missing"
                if diagnostic not in r.faults:
                    r.faults.append(diagnostic)
        signals = _synthetic_signals(i) if signal_mode == "synthetic" else Signals()
        frames.append(as_frame(r, signals))
    return validate_recording({
        "schema_version": SCHEMA_VERSION,
        "origin": {"kind": "simulation", "scenario": scenario, "seed": seed,
                   "step_seconds": dt, "start_timestamp": start_timestamp,
                   "signal_mode": signal_mode, "fault_windows": windows},
        "policy": policy, "frames": frames
    })


def record_csv(path: Path) -> dict:
    """Import the existing main.py CSV format. Only rule inputs are recoverable."""
    raw = read_bounded(path)
    stream = io.StringIO(raw.decode("utf-8-sig"), newline="")
    reader = csv.DictReader(stream, strict=True)
    frames = []
    try:
        if reader.fieldnames != list(CSV_FIELDS):
            raise ValueError("CSV must contain the exact sensor log header: " + ",".join(CSV_FIELDS))
        for row in reader:
            if len(frames) >= MAX_FRAMES:
                raise ValueError(f"CSV has more than {MAX_FRAMES} frames")
            if None in row or any(value is None for value in row.values()):
                raise ValueError("CSV row has the wrong column count")
            def parse(name: str, converter):
                return converter(row[name]) if row[name] != "" else None
            reading = Reading(timestamp=float(row["timestamp"]), source=row["source"],
                              gas_raw=parse("gas_raw", int), temperature=parse("temperature", float),
                              humidity=parse("humidity", float), flame=parse("flame", int),
                              faults=row["faults"].split(";") if row["faults"] else [])
            frames.append(as_frame(reading))
    except (ValueError, csv.Error) as exc:
        raise ValueError(f"invalid sensor CSV near line {reader.line_num}: {exc}") from exc
    return validate_recording({
        "schema_version": SCHEMA_VERSION,
        "origin": {"kind": "csv", "signal_mode": "rules"},
        "policy": capture_policy(), "frames": frames
    })
