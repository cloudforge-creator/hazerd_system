"""Fail CI for absent, empty, skipped or nonpassing JUnit test reports."""
from __future__ import annotations

import argparse
from pathlib import Path
import xml.etree.ElementTree as ET


def check_report(path: Path) -> int:
    root = ET.parse(path).getroot()
    cases = list(root.iter("testcase"))
    if not cases:
        raise ValueError("no test cases in report")
    # Count concrete test case outcomes, including collection errors/skips
    # represented as test cases by pytest. A strict xpass is a failure.
    bad = [case.get("name", "?") for case in cases
           if any(case.find(kind) is not None for kind in ("failure", "error", "skipped"))]
    # Independently inspect the top-level suite counters (some reporters
    # record aggregate counts without a corresponding test case).
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    if bad or any(int(suite.get(key, "0")) for suite in suites for key in ("failures", "errors", "skipped")):
        raise ValueError(f"nonpassing or skipped test cases: {', '.join(bad) or 'see suite counts'}")
    return len(cases)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        count = check_report(args.report)
    except (OSError, ET.ParseError, ValueError) as exc:
        raise SystemExit(f"Test quality gate failed: {exc}") from exc
    print(f"Test quality gate passed: {count} cases, no failures/errors/skips.")


if __name__ == "__main__":
    main()
