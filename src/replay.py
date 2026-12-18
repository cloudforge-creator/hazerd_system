"""Offline deterministic simulation recording and telemetry replay.

All commands/notifications are recorded in memory. The production dashboard,
serial adapters, ML providers and notification services are never initialized.
"""
from __future__ import annotations

import argparse
import copy
import platform
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np

from src.decision_engine import DecisionEngine, Level, Signals
from src.pipeline import HazardSystem
from src.response import ResponseManager
from src.sensor_reader import Reading
from src.simulator import SCENARIOS
from src.storage import Storage
from src.telemetry import (MAX_FRAMES, canonical_bytes, decision_settings, digest,
                           read_json, reading_from, record_csv, record_simulation,
                           signals_from, validate_recording, write_json)


class ReplayReader:
    """Finite input adapter with a virtual clock and purely in-memory command sink."""

    def __init__(self, frames: list[dict]):
        if not frames:
            raise ValueError("replay requires at least one frame")
        self.frames = frames
        self.index = 0
        self.timestamp = frames[0]["reading"]["timestamp"]
        self.current: Reading | None = None
        self.commands: list[dict] = []
        self.closed = False

    def clock(self) -> float:
        return self.timestamp

    def read(self) -> Reading:
        if self.closed or self.index >= len(self.frames):
            raise EOFError("replay input exhausted or closed")
        self.current = reading_from(self.frames[self.index])
        self.timestamp = self.current.timestamp
        self.index += 1
        return self.current

    def signals(self, reading: Reading) -> Signals:
        if reading is not self.current or self.index == 0 or self.closed:
            raise ValueError("signal lookup does not match the current replay reading")
        return signals_from(self.frames[self.index - 1])

    def send(self, command: str) -> None:
        if self.closed:
            raise RuntimeError("replay reader is closed")
        self.commands.append({"timestamp": self.clock(), "command": command})

    def close(self) -> None:
        self.closed = True


class ReplayNotifier:
    """Record notification intent and virtual time, without I/O or a provider."""

    def __init__(self, reader: ReplayReader):
        self.reader = reader
        self.messages: list[dict] = []

    def send(self, subject: str, body: str) -> None:
        self.messages.append({"timestamp": self.reader.clock(), "subject": subject, "body": body})


def run_replay(document: dict) -> dict:
    """Replay a complete validated recording through the actual software pipeline."""
    validate_recording(document)
    input_hash = digest(document)
    reader = ReplayReader(document["frames"])
    notifier = ReplayNotifier(reader)
    response_policy = document["policy"]["response"]
    responder = ResponseManager(
        reader, [notifier], clock=reader.clock,
        notify_cooldown=response_policy["notify_cooldown_s"],
        emergency_cooldown=response_policy["emergency_cooldown_s"],
    )
    # Deliberately hard-wired to memory. Never reuse the operator's live database.
    storage = Storage(":memory:", clock=reader.clock)
    system = HazardSystem(reader, engine=DecisionEngine(decision_settings(document["policy"])),
                          responder=responder, storage=storage, signals_provider=reader.signals)
    cycles: list[dict] = []
    try:
        system.start()
        for _ in document["frames"]:
            reading, decision, executed = system.step()
            cycles.append({
                "index": len(cycles), "reading": asdict(reading),
                "decision": asdict(decision), "executed": executed,
                "relay_latched": responder.relay_latched, "buzzer_on": responder.buzzer_on,
            })
        system.stop()
        # ORDER BY ID makes logical persistence results stable. System event
        # timestamps also come from virtual time; no wall-clock metadata is included.
        database = {
            name: storage.query(f"SELECT * FROM {name} ORDER BY id")
            for name in ("sensor_readings", "hazard_events", "alerts", "system_events")
        }
    finally:
        reader.close()
        storage.close()
    levels = Counter(cycle["decision"]["level"] for cycle in cycles)
    return {
        "report_version": 1,
        "input_sha256": input_hash,
        "origin": copy.deepcopy(document["origin"]),
        "runtime": {"python": platform.python_version(), "numpy": np.__version__},
        "summary": {
            "frames": len(cycles),
            "levels": {level.value: levels[level] for level in Level},
            "early_warning_frames": sum(c["decision"]["early_warning"] for c in cycles),
            "faulted_frames": sum(c["decision"]["degraded"] for c in cycles),
            "software_shutdown_commands": sum(c["command"] == "RELAY:0" for c in reader.commands),
            "notification_intents": len(notifier.messages),
        },
        "cycles": cycles, "commands": reader.commands,
        "notification_intents": notifier.messages, "database": database,
    }


def fault_window(value: str) -> dict:
    try:
        field, start, stop = value.split(":")
        return {"field": field, "start": int(start), "stop": int(stop)}
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError("use FIELD:START:STOP, e.g. temperature:40:46") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="generate a deterministic simulation input recording")
    record.add_argument("--scenario", choices=SCENARIOS, default="normal")
    record.add_argument("--steps", type=int, default=180, help=f"1 to {MAX_FRAMES} frames")
    record.add_argument("--seed", type=int, default=42)
    record.add_argument("--dt", type=float, default=.5, help="virtual seconds between readings")
    record.add_argument("--start-ts", type=float, default=1000.0)
    record.add_argument("--signal-mode", choices=("rules", "synthetic"), default="rules")
    record.add_argument("--drop", type=fault_window, action="append", default=[],
                        help="inject a missing field on half-open index range FIELD:START:STOP; repeatable")
    record.add_argument("--out", type=Path, required=True)
    csv_parser = commands.add_parser("from-csv", help="import a single chronological raw sensor CSV (rules only)")
    csv_parser.add_argument("--input", type=Path, required=True)
    csv_parser.add_argument("--out", type=Path, required=True)
    replay = commands.add_parser("run", help="replay into an isolated in-memory software pipeline")
    replay.add_argument("--input", type=Path, required=True)
    replay.add_argument("--out", type=Path, required=True)
    replay.add_argument("--expect", type=Path, help="compare canonical JSON with a prior replay report")
    args = parser.parse_args()
    try:
        if args.command == "record":
            doc = record_simulation(args.scenario, steps=args.steps, seed=args.seed, dt=args.dt,
                                    start_timestamp=args.start_ts, signal_mode=args.signal_mode,
                                    fault_windows=args.drop)
        elif args.command == "from-csv":
            doc = record_csv(args.input)
        else:
            document = read_json(args.input)
            doc = run_replay(document)
            if args.expect is not None:
                # Compare before creating output; a mismatch still preserves the new report.
                expected = read_json(args.expect)
                same = canonical_bytes(doc) == canonical_bytes(expected)
                write_json(args.out, doc)
                if not same:
                    print(f"MISMATCH: expected SHA256 {digest(expected)}; actual {digest(doc)}")
                    return 1
                print(f"MATCH: {digest(doc)} ({doc['summary']['frames']} frames)")
                return 0
        write_json(args.out, doc)
        print(f"{args.out}: SHA256 {digest(doc)}")
        if args.command == "run":
            print(f"Summary: {doc['summary']}")
        else:
            print(f"Recorded {len(doc['frames'])} frames; no physical I/O")
        return 0
    except (ValueError, TypeError, OSError, OverflowError, RecursionError) as exc:
        parser.exit(2, f"replay: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
