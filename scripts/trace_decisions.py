"""Emit deterministic software decision traces for regression comparison.

Run from the repository root: python -m scripts.trace_decisions --out trace.json
This is not a hardware replay mode or a field-performance evaluation.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.decision_engine import DecisionEngine, Signals
from src.simulator import SCENARIOS, SimulatedSensorReader


def make_traces() -> dict[str, list[dict]]:
    traces = {}
    for scenario in SCENARIOS:
        for with_ai in (False, True):
            reader = SimulatedSensorReader(scenario, seed=2026)
            reader.t0 = 1000.0  # fixed virtual epoch, independent of wall clock
            engine = DecisionEngine()
            trace = []
            for i in range(180):
                r = reader.read()
                if 40 <= i <= 45:
                    r.temperature = None
                    r.faults.append("temperature:missing")
                signals = (Signals(fire_prob=(i % 11) / 10, ml_hazard=(i % 9) / 10,
                                   temp_anomaly=(i % 7) / 10, ml_early_alarm=i % 17 == 1,
                                   people_in_hazard=["Demo person"] if i % 13 == 2 else [])
                           if with_ai else None)
                trace.append(asdict(engine.decide(r, signals)))
            traces[f"{scenario}-{with_ai}"] = trace
    return traces


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="output file; otherwise write JSON to stdout")
    args = parser.parse_args()
    output = json.dumps(make_traces(), sort_keys=True) + "\n"
    if args.out is None:
        print(output, end="")
    else:
        args.out.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
