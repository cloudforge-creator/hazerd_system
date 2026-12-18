"""Isolate global runtime policy mutations and make skipped CI tests fail."""
import pytest

from src import runtime_config


@pytest.fixture(autouse=True)
def runtime_policy_isolation():
    """Each test starts from defaults and leaves the original policy intact."""
    previous = runtime_config.current()
    runtime_config.reset_to_defaults()
    try:
        yield
    finally:
        runtime_config.apply(previous)
