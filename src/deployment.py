"""Typed, simulation-only container entry point.

The ordinary CLI still supports development adapters and optional models.
The deployable prototype intentionally cannot enable real hardware or external
notifications through environment variables.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
from typing import Mapping

from src.simulator import SCENARIOS

from src.version import __version__


def _integer(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    value = env.get(name, str(default))
    if not value.isascii() or not value.isdecimal() or not low <= int(value) <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return int(value)


def _boolean(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "false").lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


@dataclass(frozen=True)
class DeploymentSettings:
    data_dir: Path
    host: str
    web_port: int
    scenario: str
    seed: int
    secure_cookie: bool

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> DeploymentSettings:
        if env.get("HAZARD_MODE", "simulation") != "simulation":
            raise ValueError("container deployment supports simulation only")
        raw = env.get("HAZARD_DATA_DIR", "data")
        if not raw.strip():
            raise ValueError("HAZARD_DATA_DIR cannot be empty")
        host = env.get("HAZARD_BIND_HOST", "127.0.0.1")
        if host not in ("127.0.0.1", "0.0.0.0"):
            raise ValueError("HAZARD_BIND_HOST must be 127.0.0.1 or 0.0.0.0")
        scenario = env.get("HAZARD_SCENARIO", "normal")
        if scenario not in SCENARIOS:
            raise ValueError("unknown HAZARD_SCENARIO")
        return cls(Path(raw).expanduser().resolve(), host,
                   _integer(env, "HAZARD_WEB_PORT", 5000, 1, 65535), scenario,
                   _integer(env, "HAZARD_SEED", 42, 0, 2**32 - 1),
                   _boolean(env, "HAZARD_SECURE_COOKIE"))

    def app_args(self) -> list[str]:
        args = ["--sim", "--scenario", self.scenario, "--seed", str(self.seed),
                "--no-ml", "--no-notify", "--dashboard", "--host", self.host,
                "--web-port", str(self.web_port),
                "--db", str(self.data_dir / "hazard.db"),
                "--log", str(self.data_dir / "logs" / "sensor_log.csv"),
                "--runtime-config", str(self.data_dir / "runtime_config.json"),
                "--secret-key-path", str(self.data_dir / "secret_key")]
        if self.secure_cookie:
            args.append("--secure-cookie")
        return args

    def public_summary(self) -> dict:
        return {"version": __version__, "mode": "simulation",
                "scenario": self.scenario, "seed": self.seed, "host": self.host,
                "port": self.web_port, "secure_cookie": self.secure_cookie,
                "data_dir": str(self.data_dir), "models_enabled": False,
                "external_notifications_enabled": False}


def _terminate(_signum, _frame) -> None:
    # Reuse the app's KeyboardInterrupt/finally cleanup on a container stop.
    raise KeyboardInterrupt


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("serve", "config"), nargs="?", default="serve")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    try:
        settings = DeploymentSettings.from_env(os.environ)
        if args.action == "config":
            print(json.dumps(settings.public_summary(), sort_keys=True))
            return
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        print(json.dumps(settings.public_summary(), sort_keys=True), flush=True)
        from src.main import main as start
        previous = signal.signal(signal.SIGTERM, _terminate)
        try:
            start(settings.app_args())
        finally:
            signal.signal(signal.SIGTERM, previous)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"deployment configuration/startup failed: {exc}") from exc


if __name__ == "__main__":
    main()
