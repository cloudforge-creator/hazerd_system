"""Wires M1 -> M2 (optional AI) -> M3 -> M4 -> storage (WBS 9.7 end-to-end flow)."""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from src import config
from src.contracts import SensorReader, SignalProvider
from src.decision_engine import RANK, Decision, DecisionEngine, Level, Signals
from src.sensor_reader import Reading
from src.response import ResponseManager
from src.storage import Storage


RESET_FRESHNESS_S = config.SOFTWARE_FRESHNESS_S


class HazardSystem:
    def __init__(self, reader: SensorReader, engine: Optional[DecisionEngine] = None,
                 responder: Optional[ResponseManager] = None,
                 storage: Optional[Storage] = None,
                 signals_provider: Optional[SignalProvider] = None, *,
                 monotonic: Callable[[], float] = time.monotonic):
        self.reader = reader
        self.engine = engine or DecisionEngine()
        self.responder = responder or ResponseManager(reader)
        self.storage = storage or Storage()
        self.signals_provider = signals_provider   # reading -> Signals (AI models plug in here)
        self._prev_level = Level.SAFE
        self._prev_early = False
        self.last_decision: Decision | None = None
        self._cycle_lock = threading.Lock()
        self._clock = monotonic
        self._last_completed: float | None = None
        self._safe_sample = False
        self._fresh_valid = False
        self._started = False
        self._stopping = threading.Event()
        self.manual_arm = bool(getattr(reader, "requires_manual_arm", False))

    def start(self) -> None:
        with self._cycle_lock:
            if self._stopping.is_set():
                raise RuntimeError("system is stopping")
            self._safe_sample = self._fresh_valid = False
            self._last_completed = None
            try:
                if self.manual_arm:
                    if not self.responder.request_shutdown(force=True):
                        raise RuntimeError("startup shutdown command was not accepted")
                elif not self.responder.arm():
                    raise RuntimeError("startup enable command was not accepted")
                self.storage.log_system("start")
                self._started = True
            except Exception:
                self.responder.request_shutdown(force=True)
                raise

    def monitoring_fresh(self) -> bool:
        completed = self._last_completed
        return bool(self._started and not self._stopping.is_set() and self._fresh_valid
                    and completed is not None and 0 <= self._clock() - completed <= RESET_FRESHNESS_S)

    def can_reset(self) -> bool:
        """A status hint only; reset rechecks under the cycle lock."""
        completed = self._last_completed
        return bool(self._started and not self._stopping.is_set()
                    and self.responder.relay_latched
                    and self.responder.relay_command == "shutdown_accepted"
                    and not getattr(self.reader, "inhibited", False)
                    and not getattr(self.reader, "has_pending_samples", lambda: False)()
                    and self._safe_sample and completed is not None
                    and 0 <= self._clock() - completed <= RESET_FRESHNESS_S)

    def reset_latch(self) -> bool:
        if not self._cycle_lock.acquire(timeout=0.25):
            return False
        try:
            return self.can_reset() and self.responder.reset_latch(Level.SAFE)
        finally:
            self._cycle_lock.release()

    def step(self) -> tuple[Reading, Decision, list[str]]:
        with self._cycle_lock:
            if self._stopping.is_set():
                raise RuntimeError("system is stopping")
            self._safe_sample = False
            try:
                return self._step()
            except Exception:
                self._fresh_valid = False
                self.responder.request_shutdown()
                raise

    def _step(self) -> tuple[Reading, Decision, list[str]]:
        if getattr(self.reader, "consume_inhibit", lambda: False)():
            self.responder.request_shutdown(force=True)
        reading = self.reader.read()
        sampled = getattr(self.reader, "last_sample_monotonic", None)
        if sampled is None:
            sampled = self._clock()
        executed = []
        now = self._clock()
        previous_expired = (self._last_completed is not None
                            and now - self._last_completed > RESET_FRESHNESS_S)
        if self.manual_arm and (not reading.valid or not 0 <= now - sampled <= RESET_FRESHNESS_S
                                or previous_expired):
            was_accepted = self.responder.relay_command == "shutdown_accepted"
            if self.responder.request_shutdown() and not was_accepted:
                executed.append("RELAY_SHUTDOWN")
                self.storage.log_system("sensor_shutdown_requested", "invalid or delayed sensor cycle; no physical feedback")
        signals = self.signals_provider(reading) if self.signals_provider else Signals()
        decision = self.engine.decide(reading, signals)
        executed.extend(self.responder.execute(decision))
        self.storage.log_cycle(reading, decision)

        level_changed = decision.level != self._prev_level
        early_rise = decision.early_warning and not self._prev_early
        if level_changed or early_rise:
            self.storage.log_event(decision)
        escalated = RANK[decision.level] > RANK[self._prev_level] and decision.level != Level.SAFE
        if escalated or early_rise:
            kind = decision.level.value if escalated else "EARLY_WARNING"
            self.storage.add_alert(decision.timestamp, kind, "; ".join(decision.reasons))

        self._prev_level = decision.level
        self._prev_early = decision.early_warning
        self.last_decision = decision
        now = self._clock()
        timely = 0 <= now - sampled <= RESET_FRESHNESS_S
        if self.manual_arm:
            if not timely or self._stopping.is_set():
                if self.responder.relay_command != "shutdown_accepted" and self.responder.request_shutdown():
                    executed.append("RELAY_SHUTDOWN")
            elif reading.valid and not self.responder.relay_latched:
                heartbeat = getattr(self.reader, "heartbeat", None)
                if callable(heartbeat):
                    heartbeat()
        self._last_completed = sampled
        self._fresh_valid = timely and reading.valid
        self._safe_sample = bool(timely and reading.valid and not decision.degraded
                                 and decision.level == Level.SAFE
                                 and not decision.early_warning)
        return reading, decision, executed

    def fail_safe(self, *, force: bool = True) -> bool:
        """Serialize exceptional shutdown with dashboard re-arm and cycle I/O."""
        with self._cycle_lock:
            self._safe_sample = self._fresh_valid = False
            return self.responder.request_shutdown(force=force)

    def stop(self) -> bool:
        self._stopping.set()
        # Never close a link while a blocked worker still owns it. The firmware
        # watchdog, not a forced Python thread termination, is the fallback.
        if not self._cycle_lock.acquire(timeout=1):
            return False
        try:
            self._started = False
            accepted = not self.manual_arm or self.responder.request_shutdown(force=True)
            try:
                self.storage.log_system("stop")
            finally:
                self.reader.close()
            return accepted
        finally:
            self._cycle_lock.release()
