"""Produce a compact deterministic replay verification matrix, not field metrics."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.replay import run_replay
from src.simulator import SCENARIOS
from src.telemetry import canonical_bytes, digest, record_simulation, write_json


def verify() -> dict:
    cases = []
    for scenario in SCENARIOS:
        for mode in ("rules", "synthetic"):
            first = record_simulation(scenario, steps=180, seed=2026, signal_mode=mode)
            second = record_simulation(scenario, steps=180, seed=2026, signal_mode=mode)
            a, b = run_replay(first), run_replay(second)
            if canonical_bytes(first) != canonical_bytes(second) or canonical_bytes(a) != canonical_bytes(b):
                raise RuntimeError(f"replay not deterministic: {scenario}/{mode}")
            cases.append({"scenario": scenario, "signal_mode": mode,
                          "input_sha256": digest(first), "report_sha256": digest(a),
                          "summary": a["summary"], "identical": True})
    return {"evidence_version": 1, "scope": "offline synthetic software repeatability only",
            "seed": 2026, "steps_per_case": 180, "dt": .5, "start_timestamp": 1000.0,
            "runtime": a["runtime"], "cases": cases,
            "total_frames_per_pass": sum(c["summary"]["frames"] for c in cases)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="create a new JSON file instead of printing to stdout")
    args = parser.parse_args()
    evidence = verify()
    if args.out is not None:
        write_json(args.out, evidence)
        print(f"{args.out}: {len(evidence['cases'])} identical cases, "
              f"{evidence['total_frames_per_pass']} frames per pass")
    else:
        print(json.dumps(evidence, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
