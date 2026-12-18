"""Validate the requirements catalog and deterministically render traceability."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("docs/assurance/requirements.json")
SCHEMA = Path("docs/assurance/requirements.schema.json")
MATRIX = Path("docs/assurance/TRACEABILITY.md")


def read_json(path: Path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def checked_file(root: Path, reference: str) -> Path:
    # Require ordinary, relative, in-repository files; no URLs or path traversal.
    path = PurePosixPath(reference)
    if (path.is_absolute() or ".." in path.parts or "\\" in reference
            or str(path) != reference or ":" in reference):
        raise ValueError(f"invalid repository file reference: {reference}")
    result = root / reference
    if not result.resolve().is_relative_to(root.resolve()) or not result.is_file():
        raise ValueError(f"missing or external repository file: {reference}")
    return result


def validate(manifest, schema, root: Path = ROOT) -> None:
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(manifest), key=lambda error: str(list(error.path)))
    if errors:
        e = errors[0]
        raise ValueError(f"requirement schema violation at {list(e.path)}: {e.message}")
    ids = set()
    parsed = {}
    for item in manifest["requirements"]:
        rid = item["id"]
        if rid in ids:
            raise ValueError(f"duplicate requirement ID: {rid}")
        ids.add(rid)
        expected = {"software": "SW", "safety-software": "SW", "evaluation": "EV", "field": "FL"}[item["category"]]
        if not rid.startswith(expected + "-"):
            raise ValueError(f"requirement ID/category mismatch: {rid}")
        for filename in item["implementation"] + item["evidence"]:
            checked_file(root, filename)
        for node in item["tests"]:
            filename, function = node.split("::")
            path = checked_file(root, filename)
            if filename not in parsed:
                # Only top-level test functions are permitted; parametrization is
                # allowed and the reference identifies the test family.
                parsed[filename] = {n.name for n in ast.parse(path.read_text(encoding="utf-8")).body
                                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            if function not in parsed[filename]:
                raise ValueError(f"unknown test function for {rid}: {node}")


def escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def file_link(path: str, label=None) -> str:
    return f"[{escape_cell(label or path)}](../../{quote(path, safe='/')})"


def render(manifest) -> str:
    items = manifest["requirements"]
    counts = Counter(r["state"] for r in items)
    lines = ["# Requirements traceability matrix", "",
             "Generated from [requirements.json](requirements.json) by [check_assurance.py](../../scripts/check_assurance.py). "
             "Do not edit this table manually. Scope: academic software prototype only; no physical safety certification.", "",
             f"**{len(items)} requirements:** {counts['test_linked']} linked to software tests, {counts['target_failed']} recorded target failures, {counts['open']} open.", "",
             "Test-linked means a named executable test and source reference exist; it is not an assertion that tests just ran, "
             "that the requirement is fully proven, or that hardware is safe. Evidence files describe their own dates/scope. "
             "Open and target-failed requirements are not closed by CI success.", "",
             "| ID / category | Requirement | State | Implementation | Test families | Evidence / limitation | Acceptance / closure |",
             "|---|---|---|---|---|---|---|"]
    for item in items:
        impl = ", ".join(file_link(p) for p in item["implementation"]) or "Not established"
        tests = ", ".join(file_link(n.split("::")[0], n.split("::")[1]) for n in item["tests"]) or "Not established"
        evidence = ", ".join(file_link(p) for p in item["evidence"])
        lines.append("| " + " | ".join((item["id"] + " / " + item["category"],
            escape_cell(item["requirement"]), item["state"], impl, tests, evidence,
            escape_cell(item["acceptance"]))) + " |")
    lines += ["", "See [Phase 7 learning](../PHASE7_ASSURANCE_LEARNING.md) and [release readiness](../RELEASE_READINESS.md) for qualification of evidence.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the checked-in Markdown matrix")
    args = parser.parse_args()
    try:
        manifest, schema = read_json(ROOT / MANIFEST), read_json(ROOT / SCHEMA)
        validate(manifest, schema)
        rendered = render(manifest)
        target = ROOT / MATRIX
        if args.write:
            target.write_text(rendered, encoding="utf-8")
        elif target.read_text(encoding="utf-8") != rendered:
            raise ValueError("traceability matrix is stale; review changes and run --write")
    except (OSError, ValueError, SyntaxError) as exc:
        raise SystemExit(f"assurance gate failed: {exc}") from exc
    print(f"Assurance traceability gate passed: {len(manifest['requirements'])} requirements")


if __name__ == "__main__":
    main()
