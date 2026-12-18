"""Fail-closed checks for catalog integrity (not a certification authority)."""
from copy import deepcopy

import pytest

from scripts.check_assurance import ROOT, MANIFEST, SCHEMA, MATRIX, read_json, render, validate


@pytest.fixture
def catalog():
    return read_json(ROOT / MANIFEST), read_json(ROOT / SCHEMA)


def test_catalog_references_exist_and_generated_matrix_matches(catalog):
    data, schema = catalog
    validate(data, schema)
    assert (ROOT / MATRIX).read_text(encoding="utf-8") == render(data)


@pytest.mark.parametrize("mutation, match", [
    ("duplicate", "duplicate requirement ID"),
    ("missing_test", "unknown test function"),
    ("missing_file", "missing or external"),
    ("escape", "invalid repository file"),
    ("category", "ID/category mismatch"),
    ("no_tests", "schema violation"),
    ("field_pass", "schema violation"),
])
def test_catalog_gate_refuses_invalid_claims(catalog, mutation, match):
    data, schema = deepcopy(catalog)
    entries = data["requirements"]
    if mutation == "duplicate":
        entries.append(deepcopy(entries[0]))
    elif mutation == "missing_test":
        entries[0]["tests"] = ["tests/test_m1.py::test_nonexistent"]
    elif mutation == "missing_file":
        entries[0]["implementation"] = ["src/no_such_file.py"]
    elif mutation == "escape":
        entries[0]["evidence"] = ["../README.md"]
    elif mutation == "category":
        entries[0]["id"] = "FL-999"
    elif mutation == "no_tests":
        entries[0]["tests"] = []
    elif mutation == "field_pass":
        field = next(r for r in entries if r["category"] == "field")
        field["state"] = "test_linked"
        field["tests"] = entries[0]["tests"]
    with pytest.raises(ValueError, match=match):
        validate(data, schema)


def test_duplicate_json_keys_rejected(tmp_path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"state":"open","state":"test_linked"}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        read_json(path)
