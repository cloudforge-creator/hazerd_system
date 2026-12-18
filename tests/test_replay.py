"""Deterministic offline telemetry, response, and persistence regression tests."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from src import config, telemetry
from src.decision_engine import DecisionEngine, Level, Signals
from src.main import append_row
from src.replay import ReplayReader, run_replay
from src.sensor_reader import Reading
from src.simulator import SCENARIOS, SimulatedSensorReader
from src.telemetry import (SCHEMA, as_frame, canonical_bytes, decision_settings, digest,
                           read_json, record_csv, record_simulation, validate_recording, write_json)

ROOT = Path(__file__).resolve().parents[1]


def test_schema_is_valid_and_capture_conforms():
    Draft202012Validator.check_schema(SCHEMA)
    document = record_simulation("normal", steps=3)
    Draft202012Validator(SCHEMA).validate(document)
    assert set(document) == {"schema_version", "origin", "policy", "frames"}
    assert len(document["frames"]) == 3


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("signal_mode", ["rules", "synthetic"])
def test_repeatability_all_scenarios_and_persisted_outputs(scenario, signal_mode, monkeypatch):
    args = dict(steps=180, seed=2026, signal_mode=signal_mode)
    monkeypatch.setattr(time, "time", lambda: 123456.0)
    first = record_simulation(scenario, **args)
    r1 = run_replay(first)
    monkeypatch.setattr(time, "time", lambda: 987654321.0)
    second = record_simulation(scenario, **args)
    r2 = run_replay(second)
    assert canonical_bytes(first) == canonical_bytes(second)
    assert canonical_bytes(r1) == canonical_bytes(r2)
    assert r1["input_sha256"] == digest(first)
    assert r1["summary"]["frames"] == 180
    assert sum(r1["summary"]["levels"].values()) == 180
    assert len(r1["database"]["sensor_readings"]) == 180
    assert r1["database"]["system_events"][0]["ts"] == 1000.0
    assert r1["database"]["system_events"][-1]["ts"] == 1089.5
    assert r1["commands"][0] == {"timestamp": 1000.0, "command": "RELAY:1"}
    if scenario == "normal":
        assert r1["summary"]["levels"]["CRITICAL"] == 0
        assert r1["summary"]["software_shutdown_commands"] == 0
        if signal_mode == "rules":
            assert r1["summary"]["levels"]["SAFE"] == 180
    else:
        assert r1["summary"]["levels"]["CRITICAL"] > 0
        assert r1["summary"]["software_shutdown_commands"] == 1
        assert r1["cycles"][-1]["relay_latched"]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_replay_decisions_equal_direct_engine_for_same_inputs(scenario):
    doc = record_simulation(scenario, steps=180, seed=99, dt=.5)
    result = run_replay(doc)
    simulator = SimulatedSensorReader(scenario, seed=99, dt=.5, start_timestamp=1000.0)
    engine = DecisionEngine(decision_settings(doc["policy"]))
    for cycle in result["cycles"]:
        reading = simulator.read()
        assert cycle["reading"] == asdict(reading)
        assert canonical_bytes(cycle["decision"]) == canonical_bytes(asdict(engine.decide(reading, Signals())))


def test_replay_uses_embedded_policy_and_cooldowns_not_current_global_config(monkeypatch):
    document = record_simulation("gas_leak", steps=180, signal_mode="synthetic")
    baseline = run_replay(document)
    monkeypatch.setattr(config, "WARNING_THRESHOLD", .2)
    monkeypatch.setattr(config, "CRITICAL_THRESHOLD", .95)
    monkeypatch.setattr(config, "NOTIFY_COOLDOWN_S", 0.0)
    monkeypatch.setattr(config, "EMERGENCY_COOLDOWN_S", 0.0)
    monkeypatch.setattr(config, "MODEL_WEIGHTS", {"cnn": 1.0, "rf": 0.0, "lstm": 0.0})
    assert canonical_bytes(run_replay(document)) == canonical_bytes(baseline)
    changed = record_simulation("gas_leak", steps=180, signal_mode="synthetic")
    assert changed["policy"] != document["policy"]


def test_seed_changes_noise_fixed_epoch_and_virtual_step():
    a = record_simulation("normal", steps=20, seed=1, dt=.25, start_timestamp=50)
    b = record_simulation("normal", steps=20, seed=2, dt=.25, start_timestamp=50)
    assert [f["reading"]["timestamp"] for f in a["frames"]] == [50 + i*.25 for i in range(20)]
    assert [f["reading"]["gas_raw"] for f in a["frames"]] != [f["reading"]["gas_raw"] for f in b["frames"]]


def test_missing_sensor_fault_window_is_half_open_and_persistent_fault_remains_warning():
    doc = record_simulation("normal", steps=40, fault_windows=[
        {"field": "temperature", "start": 4, "stop": 10},
        {"field": "temperature", "start": 5, "stop": 9},
    ])
    r = run_replay(doc)
    assert r["summary"]["faulted_frames"] == 6
    assert r["cycles"][9]["decision"]["level"] == Level.WARNING
    assert "persistent_sensor_fault" in r["cycles"][9]["decision"]["reasons"]
    assert r["cycles"][10]["reading"]["temperature"] is not None
    assert r["summary"]["software_shutdown_commands"] == 0
    assert r["cycles"][5]["reading"]["faults"] == ["temperature:missing"]


@pytest.mark.parametrize("kwargs", [
    {"steps": 0}, {"steps": 10001}, {"steps": True}, {"seed": True}, {"seed": 2**63},
    {"dt": 0}, {"dt": float("inf")}, {"dt": float("nan")}, {"dt": True}, {"dt": 10**500},
    {"start_timestamp": float("inf")}, {"start_timestamp": -1},
    {"signal_mode": "live"}, {"fault_windows": [{"field": "unknown", "start": 0, "stop": 3}]},
    {"fault_windows": [{"field": "gas_raw", "start": 2, "stop": 2}]},
    {"fault_windows": [{"field": "gas_raw", "start": 1, "stop": 181}]},
])
def test_invalid_recording_options_rejected(kwargs):
    with pytest.raises(ValueError):
        record_simulation("normal", **kwargs)


@pytest.mark.parametrize("change,match", [
    (lambda d: d.update(schema_version=99), "schema"),
    (lambda d: d.update(unexpected_key=123), "schema"),
    (lambda d: d["frames"][0]["reading"].update(gas_raw=1.5), "schema"),
    (lambda d: d["frames"][0]["reading"].update(gas_raw=180.0), "integer"),
    (lambda d: d["frames"][0]["reading"].update(gas_raw=True), "schema"),
    (lambda d: d["frames"][0]["reading"].update(gas_raw=2**63), "schema"),
    (lambda d: d["frames"][0]["reading"].update(temperature=float("nan")), "finite"),
    (lambda d: d["frames"][0]["reading"].update(temperature=float("inf")), "finite"),
    (lambda d: d["frames"][0]["reading"].update(gas_raw=None), "fault"),
    (lambda d: d["frames"][0]["reading"].update(gas_raw=2000), "fault"),
    (lambda d: d["frames"][0]["reading"].update(faults=["link:no_data"]), "stale"),
    (lambda d: d["frames"][1]["reading"].update(timestamp=d["frames"][0]["reading"]["timestamp"]), "increasing"),
    (lambda d: d["frames"][1]["reading"].update(timestamp=0), "increasing"),
    (lambda d: d["frames"][0]["signals"].update(fire_prob=1.5), "schema"),
    (lambda d: d["frames"][0]["signals"].update(fire_prob=.2), "rule-only"),
    (lambda d: d["policy"]["decision"].update(warning_threshold=.9, critical_threshold=.4), "threshold"),
    (lambda d: d["policy"]["response"].update(notify_cooldown_s=-1), "schema"),
    (lambda d: d.update(frames=[]), "schema"),
])
def test_invalid_telemetry_rejected_before_any_processing(change, match):
    doc = record_simulation("normal", steps=4)
    change(doc)
    with pytest.raises(ValueError, match=match):
        run_replay(doc)


def test_completed_report_does_not_alias_input_metadata():
    document = record_simulation("normal", steps=2)
    report = run_replay(document)
    document["origin"]["scenario"] = "modified after replay"
    assert report["origin"]["scenario"] == "normal"


def test_reader_exhaustion_copy_isolation_and_current_signal_lookup():
    doc = record_simulation("normal", steps=2, signal_mode="synthetic")
    original = copy.deepcopy(doc)
    reader = ReplayReader(doc["frames"])
    first = reader.read()
    first.faults.append("local edit")
    reader.signals(first).people_in_hazard.append("local edit")
    second = reader.read()
    with pytest.raises(ValueError):
        reader.signals(first)
    assert reader.clock() == second.timestamp
    with pytest.raises(EOFError):
        reader.read()
    reader.close()
    with pytest.raises(RuntimeError):
        reader.send("TEST")
    assert doc == original


def test_csv_import_uses_existing_log_format_no_live_data_and_preserves_faults(tmp_path):
    path = tmp_path / "sensor.csv"
    simulator = SimulatedSensorReader("normal", start_timestamp=1000.0)
    a, b = simulator.read(), simulator.read()
    b.humidity = None
    b.faults = ["humidity:missing"]
    c = Reading(timestamp=1001.0, source="serial", faults=["link:no_data"])
    for reading in [a, b, c]:
        append_row(str(path), reading)
    doc = record_csv(path)
    assert doc["origin"] == {"kind": "csv", "signal_mode": "rules"}
    assert doc["frames"] == [as_frame(r) for r in (a, b, c)]
    r = run_replay(doc)
    assert r["summary"]["faulted_frames"] == 2
    assert r["database"]["sensor_readings"][-1]["source"] == "serial"
    assert r["database"]["sensor_readings"][-1]["faults"] == "link:no_data"


@pytest.mark.parametrize("body,match", [
    ("wrong,header\n1,2\n", "header"),
    ('"unterminated CSV header\n', "CSV"),
    ("timestamp,source,gas_raw,temperature,humidity,flame,faults\n1,serial,abc,25,50,0,\n", "CSV"),
    ("timestamp,source,gas_raw,temperature,humidity,flame,faults\n1,serial,180,25,50,0,\n1,serial,180,25,50,0,\n", "increasing"),
    ("timestamp,source,gas_raw,temperature,humidity,flame,faults\n1,serial,180,25,50,0,extra,field\n", "column"),
    ("timestamp,source,gas_raw,temperature,humidity,flame,faults\n1,serial,,25,50,0,\n", "fault"),
])
def test_csv_invalid_rows_rejected(tmp_path, body, match):
    path = tmp_path / "csv.csv"
    path.write_text(body)
    with pytest.raises(ValueError, match=match):
        record_csv(path)


def test_strict_json_parsing_size_and_no_overwrite(tmp_path, monkeypatch):
    path = tmp_path / "input.json"
    path.write_text('{"schema_version": 1, "schema_version": 2}')
    with pytest.raises(ValueError, match="duplicate"):
        read_json(path)
    path.write_text('{"value":NaN}')
    with pytest.raises(ValueError, match="nonstandard"):
        read_json(path)
    monkeypatch.setattr(telemetry, "MAX_FILE_BYTES", 8)
    with pytest.raises(ValueError, match="exceeds"):
        read_json(path)
    monkeypatch.setattr(telemetry, "MAX_FILE_BYTES", 1024)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        write_json(path, {"test": 1})
    assert path.read_bytes() == before


def cli(tmp_path, *args):
    result = subprocess.run([sys.executable, "-m", "src.replay", *map(str, args)],
                            cwd=tmp_path, text=True, capture_output=True, timeout=40,
                            env={**os.environ, "PYTHONPATH": str(ROOT)})
    return result


def test_cli_fresh_processes_compare_and_never_touch_live_database(tmp_path):
    inp = tmp_path / "input.json"
    expected = tmp_path / "expected.json"
    actual = tmp_path / "actual.json"
    assert cli(tmp_path, "record", "--scenario", "fire", "--steps", 80,
               "--seed", 42, "--drop", "temperature:40:46", "--out", inp).returncode == 0
    r = cli(tmp_path, "run", "--input", inp, "--out", expected)
    assert r.returncode == 0, r.stderr
    r = cli(tmp_path, "run", "--input", inp, "--out", actual, "--expect", expected)
    assert r.returncode == 0 and "MATCH:" in r.stdout, r.stderr
    assert expected.read_bytes() == actual.read_bytes()
    modified = read_json(expected)
    modified["summary"]["frames"] = 999
    wrong = tmp_path / "wrong.json"
    write_json(wrong, modified)
    mismatch = cli(tmp_path, "run", "--input", inp, "--out", tmp_path/"mismatch.json", "--expect", wrong)
    assert mismatch.returncode == 1 and "MISMATCH:" in mismatch.stdout
    old = inp.read_bytes()
    refuse = cli(tmp_path, "run", "--input", inp, "--out", inp)
    assert refuse.returncode == 2 and inp.read_bytes() == old
    assert not (tmp_path/"data").exists()
    assert not list(tmp_path.rglob("*.db"))
