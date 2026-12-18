"""M4 alert and control (WBS 7.x): buzzer, notifications, latched relay shutdown.

Relay convention: relay ENERGIZED = machine powered.  arm() issues a software enable command. Real readers start disarmed. The Uno firmware source has an off-at-boot state and heartbeat timeout,
but physical relay behavior and command acknowledgment remain unverified.
Shutdown intent remains latched even when a command cannot be accepted.
No command result constitutes physical relay feedback.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Callable, Iterable

from src import config
from src.contracts import CommandSink, Notifier
from src.decision_engine import RANK, Decision, Level

log = logging.getLogger("response")


class LogNotifier:
    """Always-available local log channel; external providers are optional."""

    def __init__(self):
        self.messages: deque[tuple[str, str]] = deque(maxlen=1000)   # bounded: runs for weeks

    def send(self, subject: str, body: str) -> None:
        self.messages.append((subject, body))
        log.warning("NOTIFY %s | %s", subject, body)


class ResponseManager:
    def __init__(self, link: CommandSink, notifiers: Iterable[Notifier] | None = None,
                 clock: Callable[[], float] = time.time,
                 notify_cooldown: float = config.NOTIFY_COOLDOWN_S,
                 *, emergency_cooldown: float | None = None):
        self.link = link
        self.notifiers = list(notifiers) if notifiers is not None else [LogNotifier()]
        self.clock = clock
        self.cooldown = notify_cooldown
        self.emergency_cooldown = emergency_cooldown  # None preserves live dashboard settings
        self.buzzer_on = False
        self.relay_latched = False
        self.relay_command = "unknown"
        self.failures: deque[dict[str, str]] = deque(maxlen=100)
        self.failure_count = 0
        self.last_failure: dict[str, str] | None = None
        self.executed: deque[dict[str, object]] = deque(maxlen=1000)   # response confirmation log (WBS 7.4.3), bounded
        self._notified_rank = 0
        self._last_notify = float("-inf")
        self._last_emergency = float("-inf")

    def _failure(self, action: str, exc: Exception) -> None:
        self.failure_count += 1
        # Exception messages from providers may contain credentials or URLs.
        self.last_failure = {"action": action, "error": type(exc).__name__}
        self.failures.append(self.last_failure)
        log.error("response %s failed: %s", action, type(exc).__name__)

    def _send(self, command: str) -> bool:
        try:
            self.link.send(command)
            return True
        except Exception as exc:
            self._failure(command, exc)
            return False

    @property
    def relay_status(self) -> str:
        if self.relay_command == "shutdown_accepted":
            return "SHUT DOWN (latched)"
        if self.relay_latched:
            return "SHUTDOWN PENDING (latched)"
        return "POWERED" if self.relay_command == "arm_accepted" else "UNKNOWN"

    def request_shutdown(self, *, force: bool = False) -> bool:
        """Latch first; retry failed sends. True means the adapter accepted the command."""
        self.relay_latched = True
        if not force and self.relay_command == "shutdown_accepted":
            return True
        self.relay_command = "shutdown_pending"
        if self._send("RELAY:0"):
            self.relay_command = "shutdown_accepted"
            return True
        return False

    def arm(self) -> bool:
        """Issue an enable request; on failure retain a shutdown latch."""
        try:
            heartbeat = getattr(self.link, "heartbeat", None)
            if callable(heartbeat):
                heartbeat()
            if self._send("RELAY:1"):
                self.relay_command = "arm_accepted"
                self.relay_latched = False
                return True
        except Exception as exc:
            self._failure("HEARTBEAT", exc)
        self.request_shutdown(force=True)
        return False

    def reset_latch(self, current_level: Level) -> bool:
        """Low-level operation; the pipeline enforces freshness and recovery eligibility."""
        if current_level != Level.SAFE or self.relay_command == "shutdown_pending":
            return False
        return self.arm()

    def _notify(self, subject: str, body: str) -> bool:
        accepted = False
        for notifier in self.notifiers:
            try:
                notifier.send(subject, body)
                accepted = True
            except Exception as exc:
                self._failure("NOTIFY", exc)
        return accepted

    def _record(self, action: str, ts: float) -> None:
        self.executed.append({"time": ts, "action": action, "sent": True})

    def execute(self, d: Decision) -> list[str]:
        done = []
        now = self.clock()

        # Critical shutdown has priority over optional response channels.
        if ("RELAY_SHUTDOWN" in d.actions or self.relay_latched) and self.relay_command != "shutdown_accepted":
            if self.request_shutdown():
                done.append("RELAY_SHUTDOWN")

        if "BUZZER_ON" in d.actions and not self.buzzer_on:
            if self._send("BUZZER:1"):
                self.buzzer_on = True
                done.append("BUZZER_ON")
        if d.level == Level.SAFE and not d.early_warning and self.buzzer_on:
            if self._send("BUZZER:0"):
                self.buzzer_on = False
                done.append("BUZZER_OFF")

        if "NOTIFY_ADMIN" in d.actions:
            rank = max(RANK[d.level], 1 if d.early_warning else 0)
            if rank > self._notified_rank or now - self._last_notify >= self.cooldown:
                subject = f"[{d.level.value}] hazard system"
                body = f"score={d.score:.2f} predicted={d.predicted_score:.2f} " + "; ".join(d.reasons)
                if self._notify(subject, body):
                    self._notified_rank = max(self._notified_rank, rank)
                    self._last_notify = now
                    done.append("NOTIFY_ADMIN")
        elif d.level == Level.SAFE and not d.early_warning:
            self._notified_rank = 0

        emergency_cooldown = (config.EMERGENCY_COOLDOWN_S if self.emergency_cooldown is None
                              else self.emergency_cooldown)
        if "NOTIFY_EMERGENCY" in d.actions and now - self._last_emergency >= emergency_cooldown:
            who = next((r for r in d.reasons if r.startswith("people_in_hazard_zone=")), "people in hazard zone")
            if self._notify("[EMERGENCY] person in hazard zone", f"system={d.level.value} score={d.score:.2f} " + who):
                self._last_emergency = now
                done.append("NOTIFY_EMERGENCY")

        for a in done:
            self._record(a, now)
        return done
