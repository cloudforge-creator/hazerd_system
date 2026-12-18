"""Software fault injection; these doubles never drive physical equipment."""
import threading
import time
from types import SimpleNamespace

import pytest

from src.decision_engine import Level, Signals
from src.ingest import QueueSensorReader
from src.pipeline import HazardSystem
from src.response import LogNotifier, ResponseManager
from src.runner import LiveState, Runner
from src.sensor_reader import SerialSensorReader, build_reading
from src.storage import Storage
from tests.test_response import make


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FaultLink:
    requires_manual_arm = True

    def __init__(self, clock):
        self.clock = clock
        self.events = []
        self.fail = set()
        self.fields = {"GAS": 180, "TEMP": 27, "HUM": 55, "FLAME": 0}

    def read(self):
        self.events.append("read")
        return build_reading(self.fields, "test", self.clock())

    def send(self, command):
        self.events.append(command)
        if command in self.fail:
            raise OSError("injected transport failure")

    def heartbeat(self):
        self.send("HEARTBEAT")

    def close(self):
        self.events.append("close")


@pytest.fixture
def rig():
    clock = Clock()
    link = FaultLink(clock)
    notes = LogNotifier()
    storage = Storage()
    response = ResponseManager(link, [notes], clock)
    system = HazardSystem(link, responder=response, storage=storage, monotonic=clock)
    yield SimpleNamespace(clock=clock, link=link, notes=notes, storage=storage,
                          response=response, system=system)
    storage.close()


def test_shutdown_precedes_buzzer_failure_and_notification_continues(rig):
    rig.link.fail.add("BUZZER:1")
    assert rig.response.execute(make(Level.CRITICAL)) == ["RELAY_SHUTDOWN", "NOTIFY_ADMIN"]
    assert rig.link.events == ["RELAY:0", "BUZZER:1"]
    assert rig.response.relay_latched and rig.response.relay_command == "shutdown_accepted"
    assert rig.response.failure_count == 1 and rig.notes.messages


def test_failed_shutdown_latches_and_retries_even_after_risk_clears(rig):
    rig.link.fail.add("RELAY:0")
    done = rig.response.execute(make(Level.CRITICAL))
    assert "RELAY_SHUTDOWN" not in done
    assert rig.response.relay_latched and rig.response.relay_status == "SHUTDOWN PENDING (latched)"
    assert not rig.response.reset_latch(Level.SAFE)
    rig.link.fail.clear()
    assert "RELAY_SHUTDOWN" in rig.response.execute(make(Level.SAFE))
    assert rig.response.relay_status == "SHUT DOWN (latched)"


def test_notifier_failure_does_not_block_other_channel_or_persistence(rig):
    class Broken:
        def send(self, *_):
            raise RuntimeError("secret-provider-detail")
    rig.response.notifiers.insert(0, Broken())
    rig.system.start()
    rig.link.fields["FLAME"] = 1
    _, decision, actions = rig.system.step()
    assert decision.level == Level.CRITICAL and "NOTIFY_ADMIN" in actions
    assert rig.storage.count("sensor_readings") == 1 and rig.notes.messages
    assert rig.response.last_failure == {"action": "NOTIFY", "error": "RuntimeError"}


def test_real_startup_disarmed_until_valid_manual_reset(rig):
    rig.system.start()
    assert rig.link.events == ["RELAY:0"]
    assert not rig.system.reset_latch()
    rig.system.step()
    assert rig.system.can_reset()
    assert rig.system.reset_latch()
    assert rig.link.events[-2:] == ["HEARTBEAT", "RELAY:1"]
    assert not rig.response.relay_latched
    rig.system.step()
    assert rig.link.events[-2:] == ["read", "HEARTBEAT"]


@pytest.mark.parametrize("fault", ["stale", "invalid", "early", "critical", "stopped", "pending"])
def test_reset_rejects_unsafe_or_incomplete_state(rig, fault):
    rig.system.start()
    rig.system.step()
    if fault == "stale":
        rig.clock.now += 2.1
    elif fault == "invalid":
        rig.link.fields.pop("TEMP")
        rig.system.step()
    elif fault == "early":
        rig.system.signals_provider = lambda _: Signals(ml_early_alarm=True)
        rig.system.step()
    elif fault == "critical":
        rig.link.fields["FLAME"] = 1
        rig.system.step()
        rig.system.engine.level = Level.SAFE
    elif fault == "stopped":
        rig.system.stop()
    elif fault == "pending":
        rig.link.fail.add("RELAY:0")
        rig.response.request_shutdown(force=True)
    assert not rig.system.reset_latch()
    assert "RELAY:1" not in rig.link.events


def test_arm_failure_remains_latched_and_attempts_shutdown(rig):
    rig.system.start()
    rig.system.step()
    rig.link.fail.add("RELAY:1")
    assert not rig.system.reset_latch()
    assert rig.link.events[-2:] == ["RELAY:1", "RELAY:0"]
    assert rig.response.relay_latched


def test_invalid_sample_requests_shutdown_before_model_provider(rig):
    rig.system.start()
    rig.system.step()
    assert rig.system.reset_latch()
    rig.link.fields.pop("TEMP")
    def provider(_):
        assert rig.link.events[-1] == "RELAY:0"
        return Signals()
    rig.system.signals_provider = provider
    rig.system.step()
    assert rig.response.relay_latched and rig.link.events[-1] == "RELAY:0"


def test_slow_processing_and_storage_error_do_not_refresh_heartbeat(rig, monkeypatch):
    rig.system.start()
    rig.system.step()
    assert rig.system.reset_latch()
    rig.link.events.clear()
    def slow(_):
        rig.clock.now += 2.1
        return Signals()
    rig.system.signals_provider = slow
    rig.system.step()
    assert rig.response.relay_latched and "HEARTBEAT" not in rig.link.events
    rig.system.signals_provider = None
    rig.system.step()
    assert rig.system.reset_latch()
    rig.link.events.clear()
    def broken(*_):
        raise OSError("database unavailable")
    monkeypatch.setattr(rig.storage, "log_cycle", broken)
    with pytest.raises(OSError):
        rig.system.step()
    assert rig.link.events == ["read", "RELAY:0"] and not rig.system.can_reset()


def test_heartbeat_failure_requests_shutdown(rig):
    rig.system.start()
    rig.system.step()
    assert rig.system.reset_latch()
    rig.link.fail.add("HEARTBEAT")
    with pytest.raises(OSError):
        rig.system.step()
    assert rig.link.events[-2:] == ["HEARTBEAT", "RELAY:0"]
    assert rig.response.relay_latched


def test_stop_requests_shutdown_before_closing(rig):
    rig.system.start()
    rig.system.step()
    assert rig.system.reset_latch()
    assert rig.system.stop()
    assert rig.link.events[-2:] == ["RELAY:0", "close"]


def test_reset_cannot_race_in_progress_cycle(rig):
    rig.system.start()
    rig.system.step()
    entered, release = threading.Event(), threading.Event()
    def provider(_):
        entered.set()
        assert release.wait(3)
        return Signals()
    rig.system.signals_provider = provider
    thread = threading.Thread(target=rig.system.step)
    thread.start()
    try:
        assert entered.wait(1)
        assert not rig.system.reset_latch()
        assert "RELAY:1" not in rig.link.events
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive()


def test_queue_does_not_return_expired_sensor_data():
    clock = Clock()
    reader = QueueSensorReader(timeout=.01, clock=clock, monotonic=clock)
    reader.put({"gas": 180, "temp": 27, "hum": 55, "flame": 0})
    clock.now += 2.1
    reading = reader.read()
    assert reading.faults == ["link:stale"] and reading.gas_raw is None


def test_queue_shutdown_supersedes_enable_and_survives_optional_command_overflow():
    reader = QueueSensorReader()
    reader.send("RELAY:1")
    reader.send("RELAY:0")
    for i in range(40):
        reader.send(str(i))
    commands = reader.take_commands()
    assert commands[0] == "RELAY:0" and "RELAY:1" not in commands and len(commands) == 21
    assert reader.take_commands() == ["RELAY:0"]


@pytest.mark.parametrize("reason", ["expired", "inhibited"])
def test_queue_expired_or_inhibited_enable_cannot_be_delivered(reason):
    clock = Clock()
    reader = QueueSensorReader(monotonic=clock)
    reader.send("RELAY:1")
    if reason == "expired":
        clock.now += 2.1
    assert reader.take_commands(safe_transport=reason != "inhibited") == ["RELAY:0"]
    with pytest.raises(OSError):
        reader.send("RELAY:1")
    assert reader.consume_inhibit()


def test_serial_read_does_not_send_heartbeat_and_short_write_is_rejected():
    reader = SerialSensorReader.__new__(SerialSensorReader)
    writes = []
    reader.ser = SimpleNamespace(
        readline=lambda: b"GAS:180,TEMP:27,HUM:55,FLAME:0\n",
        write=lambda data: writes.append(data) or len(data)-1)
    assert reader.read().valid and writes == []
    with pytest.raises(OSError, match="incomplete"):
        reader.send("RELAY:0")


def test_runner_startup_and_logging_failure_preserve_shutdown_attempt(rig, monkeypatch):
    def broken(*_):
        raise OSError("logging unavailable")
    monkeypatch.setattr(rig.storage, "log_system", broken)
    live = LiveState()
    runner = Runner(rig.system, live, .5, False)
    runner.run()
    assert live.crashed and rig.response.relay_latched and rig.link.events.count("RELAY:0") >= 2
    assert live.errors >= 1


def test_stall_health_is_detectable_without_claiming_actuation(rig):
    live = LiveState()
    runner = Runner(rig.system, live, .5, False)
    assert not runner.stalled()
    live.last_progress = time.monotonic() - 6
    assert runner.stalled() and rig.link.events == []


def test_http_api_inhibits_when_monitoring_stale_and_retains_shutdown():
    from src.dashboard import create_app
    from src.users import UserStore
    clock = Clock()
    reader = QueueSensorReader(clock=clock, monotonic=clock)
    storage = Storage()
    system = HazardSystem(reader, storage=storage, monotonic=clock)
    live = LiveState()
    try:
        system.start()
        app = create_app(system, live, UserStore(storage), "test-secret",
                         ingest=reader, device_key="test-device")
        client = app.test_client()
        def post(fields):
            response = client.post("/api/v1/ingest", json=fields,
                                   headers={"Authorization": "Bearer test-device"})
            assert response.status_code == 200
            return response.get_json()["commands"]
        fields = {"gas": 180, "temp": 27, "hum": 55, "flame": 0}
        assert post(fields) == ["RELAY:0"]
        live.update(*system.step())
        assert system.reset_latch()
        assert post(fields) == ["RELAY:1"]
        live.update(*system.step())
        clock.now += 2.1
        assert post(fields) == ["RELAY:0"]
        assert reader.inhibited and not system.reset_latch()
        live.update(*system.step())
        assert system.responder.relay_latched
        assert post(fields) == ["RELAY:0"]
        assert not system.reset_latch()  # unseen queued sample
    finally:
        system.stop()
        storage.close()
