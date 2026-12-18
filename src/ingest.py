"""HTTP sensor input (WBS 2.4.6): an ESP32 (or anything) POSTs readings to /api/ingest.

QueueSensorReader looks like SerialSensorReader to the pipeline. Commands for the device (RELAY:0, BUZZER:1 ...)
are returned in the HTTP reply, so the device needs no inbound connection. If no reading arrives within
`timeout` seconds the reader reports a link:no_data FAULT (never a stale value), which the decision engine
turns into an explicit fault. The hardware-mode pipeline separately latches shutdown intent.
"""
from __future__ import annotations

import queue
import threading
import time
from collections import deque
from typing import Optional

from src import config
from src.sensor_reader import Reading, build_reading


class QueueSensorReader:
    requires_manual_arm = True

    def __init__(self, timeout: float = 2.0, clock=time.time, *, monotonic=time.monotonic):
        self.q = queue.Queue(maxsize=50)
        self.timeout, self.clock = timeout, clock
        self.commands = deque(maxlen=20)
        self.monotonic = monotonic
        self.last_sample_monotonic: Optional[float] = None
        self._relay: str | None = None
        self._arm_deadline = 0.0
        self.inhibited = False
        self._lock = threading.Lock()
        self.last_ingest: Optional[float] = None
        self.port = "http-ingest"

    def put(self, fields: dict) -> Reading:
        reading = build_reading({k.upper(): v for k, v in fields.items()}, "http", self.clock())
        with self._lock:
            sample = (self.monotonic(), reading)
            if self.q.full():
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass
            self.q.put_nowait(sample)
            self.last_ingest = self.clock()
        return reading

    def read(self) -> Reading:
        try:
            stamp, reading = self.q.get(timeout=self.timeout)
            self.last_sample_monotonic = stamp
            if self.monotonic() - stamp <= config.SOFTWARE_FRESHNESS_S:
                return reading
            fault = "link:stale"
        except queue.Empty:
            self.last_sample_monotonic = None
            fault = "link:no_data"
        return Reading(timestamp=self.clock(), faults=[fault], source="http")

    def send(self, command: str) -> None:
        with self._lock:
            if command in ("RELAY:0", "RELAY:1"):
                # Separate from bounded optional commands so shutdown cannot be
                # evicted or left behind an obsolete enable command.
                if command == "RELAY:1" and self.inhibited:
                    raise OSError("HTTP relay arm inhibited")
                self._relay = command
                self._arm_deadline = self.monotonic() + config.SOFTWARE_FRESHNESS_S
            else:
                self.commands.append(command)

    def has_pending_samples(self) -> bool:
        return not self.q.empty()

    def consume_inhibit(self) -> bool:
        with self._lock:
            previous = self.inhibited
            self.inhibited = False
            return previous

    def take_commands(self, *, safe_transport: bool = True) -> list:
        with self._lock:
            if not safe_transport or (self._relay == "RELAY:1" and self.monotonic() > self._arm_deadline):
                self._relay = "RELAY:0"
                self.inhibited = True
            out = list(self.commands)
            self.commands.clear()
            if self._relay:
                out.insert(0, self._relay)
                # Repeat shutdown until an explicit arm replaces it; a lost HTTP
                # response cannot consume the only shutdown request.
                if self._relay == "RELAY:1":
                    self._relay = None
            return out

    def close(self) -> None:
        pass
