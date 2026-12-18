"""Structural interfaces at the runtime component boundaries.

Implementations need not inherit a base class. A simulator, serial reader, HTTP
reader or test double works if it provides the same methods. The protocols are
for static typing and structural checks; they do not certify sensor or AI output.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from src.decision_engine import Signals
    from src.sensor_reader import Reading


@runtime_checkable
class CommandSink(Protocol):
    def send(self, command: str) -> None:
        """Issue a software command, not an assertion of physical actuation."""
        ...


@runtime_checkable
class SensorReader(CommandSink, Protocol):
    def read(self) -> Reading:
        """Return a canonical reading, including any explicit faults."""
        ...

    def close(self) -> None:
        ...


@runtime_checkable
class SignalProvider(Protocol):
    def __call__(self, reading: Reading, /) -> Signals:
        """Return optional model/occupancy signals for the current reading."""
        ...


@runtime_checkable
class Notifier(Protocol):
    def send(self, subject: str, body: str) -> object:
        """Accept a notification request; provider delivery is not guaranteed."""
        ...
