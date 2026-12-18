"""Run the explicitly bounded safety software checks as ordinary core tests."""
import logging

from scripts.verify_safety_bounds import verify_ai_only, verify_response


def test_bounded_response_traces(caplog):
    with caplog.at_level(logging.CRITICAL, logger="response"):
        result = verify_response()
    assert result["traces"] == 8192
    assert result["transitions"] == 32768
    assert result["counterexamples"] == 0


def test_bounded_ai_only_guard():
    result = verify_ai_only()
    assert result["cases"] == 128
    assert result["counterexamples"] == 0
