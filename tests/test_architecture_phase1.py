"""Phase 1 software-only architecture regressions (no device or external provider)."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from threading import Barrier, Event
import json

import pytest

from src import config, runtime_config
from src.ai_runtime import MLSignals
from src.contracts import CommandSink, Notifier, SensorReader, SignalProvider
from src.decision_engine import DecisionEngine, Level, Signals
from src.fire_cnn import FireSignals
from src.ingest import QueueSensorReader
from src.personnel.monitor import PersonnelMonitor
from src.pipeline import HazardSystem
from src.response import LogNotifier, ResponseManager
from src.sensor_reader import SerialSensorReader
from src.settings import DecisionSettings, ModelWeights
from src.signals import CombinedSignals
from src.simulator import SCENARIOS, SimulatedSensorReader
from src.storage import Storage
from src.temp_anomaly import TempAnomaly
from tests.helpers import reading


@pytest.fixture(autouse=True)
def restore_runtime_settings():
    original = runtime_config.current()
    yield
    runtime_config.apply(original)


def test_snapshot_is_typed_and_deeply_immutable():
    settings = DecisionSettings.capture()
    assert settings.warning_threshold == config.WARNING_THRESHOLD
    assert settings.critical_threshold == config.CRITICAL_THRESHOLD
    assert settings.model_weights == ModelWeights(0.50, 0.25, 0.25)
    with pytest.raises(FrozenInstanceError):
        settings.warning_threshold = 0.5
    with pytest.raises(FrozenInstanceError):
        settings.model_weights.cnn = 0.0
    new_settings = replace(settings, warning_threshold=0.5)
    assert settings.warning_threshold != new_settings.warning_threshold


@pytest.mark.parametrize("kwargs", [
    {"warning_threshold": float("nan")},
    {"gas_critical": 300},
    {"gas_critical_consec": 1.5},
    {"clear_cycles": True},
    {"temp_rate_critical": 0},
    {"critical_threshold": 0.3},
])
def test_invalid_policy_is_rejected(kwargs):
    with pytest.raises(ValueError):
        replace(DecisionSettings.capture(), **kwargs)


@pytest.mark.parametrize("weights", [(-1.0, 0.25, 0.25), (float("inf"), 0.25, 0.25), (True, 0.25, 0.25)])
def test_invalid_weights_rejected(weights):
    with pytest.raises(ValueError):
        ModelWeights(*weights)


def test_fixed_policy_isolated_from_live_dashboard_changes():
    fixed = DecisionEngine(replace(DecisionSettings.capture(), warning_threshold=0.55))
    live = DecisionEngine()
    # Gas score = 0.35 under the existing 300..600 ramp.
    assert fixed.decide(reading(0, gas=405)).level == Level.SAFE
    assert live.decide(reading(0, gas=405)).level == Level.SAFE
    changed, errors = runtime_config.update({"WARNING_THRESHOLD": 0.30})
    assert not errors and "WARNING_THRESHOLD" in changed
    assert fixed.decide(reading(0.5, gas=405)).level == Level.SAFE
    assert live.decide(reading(0.5, gas=405)).level == Level.WARNING


def test_one_cycle_uses_one_snapshot_even_if_config_changes_mid_cycle(monkeypatch):
    engine = DecisionEngine()

    def edit_during_forecast(ts, score):
        _, errors = runtime_config.update({"CRITICAL_THRESHOLD": 0.60})
        assert not errors
        return 0.65, 0.02

    monkeypatch.setattr(engine.forecaster, "update", edit_during_forecast)
    # The first decision captured 0.70; the newly approved 0.60 only affects the next cycle.
    assert engine.decide(reading(0)).predicted_level == Level.WARNING
    assert engine.decide(reading(0.5)).predicted_level == Level.CRITICAL


def test_injected_weights_renormalize_available_models_without_changing_global_defaults():
    settings = replace(DecisionSettings.capture(), model_weights=ModelWeights(0.0, 2.0, 0.0))
    d = DecisionEngine(settings).decide(reading(0), Signals(ml_hazard=0.60, temp_anomaly=0.2))
    assert d.ml_score == pytest.approx(0.60)
    assert DecisionSettings.capture().model_weights == ModelWeights(0.50, 0.25, 0.25)


@pytest.mark.parametrize("bad", [2.1, "2.1", "2.0000000000000001", True, False, "NaN", float("inf"), "1e9999999", None, []])
def test_invalid_integer_edit_never_applies_partial_updates(bad):
    before = runtime_config.current()
    changed, errors = runtime_config.update({"CLEAR_CYCLES": bad, "WARNING_THRESHOLD": 0.35})
    assert not changed and errors
    assert runtime_config.current() == before


@pytest.mark.parametrize("bad_json", ["[]", "null", "true", "3", '"text"', '{"CLEAR_CYCLES": Infinity}', '{"CLEAR_CYCLES": 2.5}'])
def test_bad_persisted_json_is_reported_not_crashed(tmp_path, bad_json):
    path = tmp_path / "settings.json"
    path.write_text(bad_json, encoding="utf-8")
    before = runtime_config.current()
    assert runtime_config.load_overrides(str(path))
    assert runtime_config.current() == before


def test_valid_multi_field_update_persists_and_updates_snapshot(tmp_path):
    path = tmp_path / "settings.json"
    link = SimulatedSensorReader()
    responder = ResponseManager(link)
    changed, errors = runtime_config.update({"WARNING_THRESHOLD": "0.75", "CRITICAL_THRESHOLD": 0.85,
                                             "CLEAR_CYCLES": "8.0", "NOTIFY_COOLDOWN_S": "10"},
                                            responder, path=str(path))
    assert not errors and len(changed) == 4
    snapshot = DecisionSettings.capture()
    assert (snapshot.warning_threshold, snapshot.critical_threshold, snapshot.clear_cycles) == (0.75, 0.85, 8)
    assert responder.cooldown == 10.0
    assert json.loads(path.read_text(encoding="utf-8")) == runtime_config.current()


def test_failed_atomic_write_leaves_prior_file_and_live_settings(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    runtime_config.save(str(path))
    original_text = path.read_text(encoding="utf-8")
    before = runtime_config.current()
    responder = ResponseManager(SimulatedSensorReader())
    previous_cooldown = responder.cooldown

    def fail_replace(*args):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(runtime_config.os, "replace", fail_replace)
    changed, errors = runtime_config.update({"WARNING_THRESHOLD": 0.35, "NOTIFY_COOLDOWN_S": 10},
                                            responder, path=str(path))
    assert not changed and any("could not save" in err for err in errors)
    assert path.read_text(encoding="utf-8") == original_text
    assert runtime_config.current() == before and responder.cooldown == previous_cooldown
    assert list(tmp_path.iterdir()) == [path]


def test_slow_persistence_does_not_block_decision_snapshot(tmp_path, monkeypatch):
    entered, release = Event(), Event()
    before = DecisionSettings.capture()
    real_write = runtime_config._write_atomic

    def slow_write(path, values):
        entered.set()
        if not release.wait(timeout=5):
            raise OSError("test persistence wait timed out")
        real_write(path, values)

    monkeypatch.setattr(runtime_config, "_write_atomic", slow_write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        edit = pool.submit(runtime_config.update, {"WARNING_THRESHOLD": 0.35},
                           path=str(tmp_path / "settings.json"))
        try:
            assert entered.wait(timeout=2)
            read = pool.submit(DecisionSettings.capture)
            assert read.result(timeout=2) == before
        finally:
            release.set()
        _, errors = edit.result(timeout=5)
        assert not errors
    assert DecisionSettings.capture().warning_threshold == 0.35


def test_concurrent_snapshots_never_see_mixed_thresholds():
    pairs = ((0.35, 0.55), (0.75, 0.85))
    assert not runtime_config.update(dict(zip(("WARNING_THRESHOLD", "CRITICAL_THRESHOLD"), pairs[0])))[1]

    barrier = Barrier(2, timeout=5)

    def edit():
        barrier.wait()
        for i in range(200):
            w, c = pairs[i % 2]
            assert not runtime_config.update({"WARNING_THRESHOLD": w, "CRITICAL_THRESHOLD": c})[1]

    def observe():
        barrier.wait()
        for _ in range(200):
            settings = DecisionSettings.capture()
            assert (settings.warning_threshold, settings.critical_threshold) in pairs

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(edit), pool.submit(observe)]
        for future in futures:
            future.result(timeout=10)


def test_structural_protocols_accept_existing_adapters_without_hardware():
    assert isinstance(SimulatedSensorReader(), SensorReader)
    assert isinstance(QueueSensorReader(), SensorReader)
    assert issubclass(SerialSensorReader, SensorReader)
    assert issubclass(SimulatedSensorReader, CommandSink)
    assert isinstance(LogNotifier(), Notifier)
    for cls in (MLSignals, FireSignals, TempAnomaly, PersonnelMonitor, CombinedSignals):
        assert issubclass(cls, SignalProvider)


def test_reader_and_provider_can_be_replaced_without_changing_pipeline():
    reader = QueueSensorReader(timeout=0.01, clock=lambda: 1.0)

    def provider(r):
        return Signals(ml_hazard=0.2)

    assert isinstance(provider, SignalProvider)
    storage = Storage()
    system = HazardSystem(reader, signals_provider=CombinedSignals(provider), storage=storage,
                          responder=ResponseManager(reader, notifiers=[]))
    try:
        system.start()
        assert reader.take_commands() == ["RELAY:0"]
        reader.put({"gas": 180, "temp": 27, "hum": 55, "flame": 1})
        r, decision, executed = system.step()
        assert r.source == "http" and decision.level == Level.CRITICAL
        assert system.responder.relay_latched and "RELAY:0" in reader.take_commands()
        assert storage.count("sensor_readings") == 1 and storage.count("alerts") == 1
    finally:
        system.stop()
        storage.close()


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_fixed_default_and_live_default_policy_have_identical_decisions(scenario):
    sim = SimulatedSensorReader(scenario, seed=2026)
    sim.t0 = 1000.0
    fixed = DecisionEngine(DecisionSettings.capture())
    live = DecisionEngine()
    for i in range(180):
        r = sim.read()
        if 40 <= i <= 45:
            r.temperature = None
            r.faults.append("temperature:missing")
        signals = Signals(fire_prob=(i % 11) / 10, ml_hazard=(i % 9) / 10,
                          temp_anomaly=(i % 7) / 10, ml_early_alarm=i % 17 == 1)
        assert fixed.decide(r, signals) == live.decide(r, signals)
