"""Exhaustive finite-domain software checks (not a proof of physical safety)."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from hashlib import sha256
from itertools import product
import json
import logging
from pathlib import Path

from src.decision_engine import Decision, DecisionEngine, Level, Signals
from src.response import ResponseManager
from src.sensor_reader import build_reading
from src.settings import DecisionSettings

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evaluation/safety-bounds-evidence.json"
DEPTH = 4
OPERATIONS = (
    "critical_ok", "critical_shutdown_failure", "safe_ok", "safe_shutdown_failure",
    "reset_safe_ok", "reset_enable_failure", "reset_both_failure", "reset_warning",
)


def require(condition: bool, context: object) -> None:
    if not condition:
        raise AssertionError(f"bounded invariant counterexample: {context}")


class CommandFixture:
    def __init__(self):
        self.attempts = []
        self.fail = set()

    def send(self, command):
        self.attempts.append(command)
        if command in self.fail:
            raise OSError("simulated adapter rejection")


def decision(level):
    return Decision(timestamp=1000.0, level=level, score=float(level == Level.CRITICAL),
                    gas_score=0.0, temp_score=0.0, fire_score=0.0,
                    predicted_score=0.0, predicted_level=level, early_warning=False,
                    degraded=False, actions=["RELAY_SHUTDOWN"] if level == Level.CRITICAL else [])


def expected_transition(state, operation):
    """Independent three-state specification, not an implementation mirror.

    Return (logical command state, expected command attempts, reset result or
    None, whether a shutdown was accepted during a monitoring decision).
    """
    if operation.startswith(("critical_", "safe_")):
        needs_shutdown = operation.startswith("critical_") or state == "pending"
        if state == "latched" or not needs_shutdown:
            return state, [], None, False
        ok = not operation.endswith("failure")
        return ("latched" if ok else "pending"), ["RELAY:0"], None, ok
    if operation == "reset_warning" or state == "pending":
        return state, [], False, False
    if operation == "reset_safe_ok":
        return "enabled", ["RELAY:1"], True, False
    if operation == "reset_enable_failure":
        return "latched", ["RELAY:1", "RELAY:0"], False, False
    if operation == "reset_both_failure":
        return "pending", ["RELAY:1", "RELAY:0"], False, False
    raise ValueError(operation)


def verify_response():
    count = transitions = 0
    command_states = {"enabled": "arm_accepted", "latched": "shutdown_accepted",
                      "pending": "shutdown_pending"}
    for initial, sequence in product(("enabled", "latched"), product(OPERATIONS, repeat=DEPTH)):
        link = CommandFixture()
        manager = ResponseManager(link, notifiers=[], clock=lambda: 1000.0)
        require(manager.arm() if initial == "enabled" else manager.request_shutdown(), initial)
        state = initial
        count += 1
        for position, operation in enumerate(sequence):
            context = (initial, sequence[:position + 1], state)
            link.attempts.clear()
            link.fail = set()
            if "shutdown_failure" in operation or operation == "reset_both_failure":
                link.fail.add("RELAY:0")
            if operation in ("reset_enable_failure", "reset_both_failure"):
                link.fail.add("RELAY:1")
            expected, attempts, reset, accepted = expected_transition(state, operation)
            if operation.startswith("reset_"):
                actual_reset = manager.reset_latch(Level.WARNING if operation == "reset_warning" else Level.SAFE)
                require(actual_reset == reset, (context, "reset result", actual_reset, reset))
            else:
                actions = manager.execute(decision(Level.CRITICAL if operation.startswith("critical_") else Level.SAFE))
                require(("RELAY_SHUTDOWN" in actions) == accepted,
                        (context, "accepted shutdown record", actions, accepted))
            require(link.attempts == attempts, (context, "command sequence", link.attempts, attempts))
            require(manager.relay_command == command_states[expected],
                    (context, "command state", manager.relay_command, expected))
            require(manager.relay_latched == (expected != "enabled"), (context, "latch"))
            state = expected
            transitions += 1
    require(count == 2 * len(OPERATIONS) ** DEPTH and transitions == count * DEPTH, "coverage")
    return {"initial_states": ["enabled", "latched"], "operation_alphabet": list(OPERATIONS),
            "sequence_length": DEPTH, "traces": count, "transitions": transitions,
            "counterexamples": 0}


def verify_ai_only():
    settings = DecisionSettings.capture()
    # Fixed benign, valid input below the configured gas/temperature safe bounds.
    require(settings.gas_safe_max >= 0 and settings.temp_safe_max >= 27, "benign fixture outside policy")
    reading = build_reading({"GAS": 0, "TEMP": 27, "HUM": 55, "FLAME": 0}, "bounded-check", 1000.0)
    require(reading.valid, "benign fixture invalid")
    values = (None, 0.0, 0.5, 1.0)
    count = 0
    for cnn, rf, lstm, early in product(values, values, values, (False, True)):
        signals = Signals(fire_prob=cnn, ml_hazard=rf, temp_anomaly=lstm, ml_early_alarm=early)
        result = DecisionEngine(settings).decide(reading, signals)
        require(result.level != Level.CRITICAL and "RELAY_SHUTDOWN" not in result.actions,
                ("AI_ONLY", cnn, rf, lstm, early, result.level))
        count += 1
    return {"initial_decision_level": "SAFE", "readings": {"gas_raw": 0, "temperature": 27, "humidity": 55, "flame": 0},
            "model_scores": list(values), "early_alarm_values": [False, True], "cases": count,
            "policy": asdict(settings), "counterexamples": 0}


def report():
    paths = ("scripts/verify_safety_bounds.py", "src/response.py", "src/decision_engine.py",
             "src/settings.py", "src/config.py", "src/predictive.py", "src/sensor_reader.py")
    return {"schema_version": 1, "method": "exhaustive enumeration of defined finite software domains",
            "scope": "mock command adapter and fresh benign decision-engine instances only",
            "source_text_sha256": {p: sha256((ROOT / p).read_text(encoding="utf-8").encode("utf-8")).hexdigest() for p in paths},
            "response": verify_response(), "ai_only": verify_ai_only(),
            "limitations": ["Not arbitrary-length or all-input proof; no concurrency, timing, I/O or hardware model.",
                            "Low-level response reset only; authorization/freshness/transport gates tested separately.",
                            "AI domain uses fixed benign reading, default policy and fresh engine; other combinations remain covered by separate tests.",
                            "No independent electrical, calibration, real-data or certification evidence."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the checked-in evidence")
    args = parser.parse_args()
    logger = logging.getLogger("response")
    previous = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        result = report()
    finally:
        logger.setLevel(previous)
    if args.write:
        REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif json.loads(REPORT.read_text(encoding="utf-8")) != result:
        raise SystemExit("safety bounds evidence differs; investigate and regenerate only after review")
    print(f"Bounded checks passed: {result['response']['traces']} traces, "
          f"{result['response']['transitions']} transitions, {result['ai_only']['cases']} AI-only cases")


if __name__ == "__main__":
    main()
