"""Reproducible property tests with generated readings and command sequences."""
import math

from hypothesis import given, settings, strategies as st

from src import config
from src.decision_engine import DecisionEngine, Level, Signals
from src.response import ResponseManager
from src.sensor_reader import build_reading
from src.settings import DecisionSettings
from tests.helpers import FakeLink
from tests.test_response import make

CHECK = settings(max_examples=120, derandomize=True, database=None, deadline=None)
raw_field = st.one_of(st.none(), st.integers(min_value=-(10**100), max_value=10**100),
                      st.floats(allow_nan=True, allow_infinity=True), st.text(max_size=30))
probability = st.one_of(st.none(), st.floats(min_value=0, max_value=1, allow_nan=False))


@CHECK
@given(st.fixed_dictionaries({k: raw_field for k in ("GAS", "TEMP", "HUM", "FLAME")}))
def test_sensor_parser_never_produces_nonfinite_or_sqlite_unrepresentable_values(fields):
    reading = build_reading(fields, "property-test", 1000)
    for field, (lo, hi) in config.VALID_RANGES.items():
        value = getattr(reading, field)
        assert value is None or math.isfinite(value)
        if field in ("gas_raw", "flame") and value is not None:
            assert type(value) is int and -(2**63) <= value < 2**63
        if reading.valid:
            assert value is not None and lo <= value <= hi


@CHECK
@given(st.integers(0, 1023), st.floats(-10, 80), st.floats(0, 100), st.integers(0, 1),
       probability, probability, probability)
def test_decision_scores_bounded_and_critical_shutdown_consistent(gas, temp, hum, flame, cnn, rf, lstm):
    reading = build_reading({"GAS": gas, "TEMP": temp, "HUM": hum, "FLAME": flame},
                            "property-test", 1000)
    decision = DecisionEngine(DecisionSettings.capture()).decide(
        reading, Signals(fire_prob=cnn, ml_hazard=rf, temp_anomaly=lstm))
    for score in (decision.score, decision.gas_score, decision.temp_score, decision.fire_score,
                  decision.ml_score, decision.predicted_score):
        assert math.isfinite(score) and 0 <= score <= 1
    assert ("RELAY_SHUTDOWN" in decision.actions) == (decision.level == Level.CRITICAL)
    if flame:
        assert decision.level == Level.CRITICAL


@CHECK
@given(st.lists(st.tuples(st.sampled_from(list(Level)), st.booleans(), st.booleans()),
                min_size=1, max_size=30))
def test_shutdown_latch_survives_generated_failure_and_level_sequences(sequence):
    class Link(FakeLink):
        fail_relay = fail_buzzer = False
        def send(self, command):
            if (command == "RELAY:0" and self.fail_relay) or (command.startswith("BUZZER:") and self.fail_buzzer):
                raise OSError("injected")
            super().send(command)
    link = Link()
    response = ResponseManager(link, notifiers=[])
    latched = accepted = False
    for level, fail_relay, fail_buzzer in sequence:
        link.fail_relay, link.fail_buzzer = fail_relay, fail_buzzer
        latched = latched or level == Level.CRITICAL
        accepted = accepted or (latched and not fail_relay)
        response.execute(make(level))
        assert response.relay_latched == latched
        assert (response.relay_command == "shutdown_accepted") == accepted
        assert link.sent.count("RELAY:0") <= 1 and "RELAY:1" not in link.sent
