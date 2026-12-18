"""Exercise the deployed simulation dashboard over real HTTP (localhost only)."""
from __future__ import annotations

import argparse
from http.cookiejar import CookieJar
import json
import re
import time
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor


def smoke(base: str, username: str, password: str, timeout: float = 60) -> dict:
    parts = urlsplit(base)
    if parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost") or parts.path not in ("", "/"):
        raise ValueError("smoke test accepts only a loopback HTTP fixture")
    base = base.rstrip("/")
    client = build_opener(HTTPCookieProcessor(CookieJar()))
    deadline = time.monotonic() + timeout
    while True:
        try:
            with client.open(base + "/readyz", timeout=3) as result:
                if json.load(result) == {"status": "ready"}:
                    break
        except (OSError, URLError):
            pass
        if time.monotonic() >= deadline:
            raise TimeoutError("deployment did not become ready")
        time.sleep(0.25)
    with client.open(base + "/login", timeout=5) as result:
        login = result.read().decode()
    csrf = re.search(r'name="csrf_token" value="([0-9a-f]+)"', login)
    if csrf is None:
        raise RuntimeError("login has no CSRF token")
    with client.open(base + "/login", urlencode({"username": username, "password": password,
                                                  "csrf_token": csrf.group(1)}).encode(), timeout=5) as result:
        if result.geturl() != base + "/":
            raise RuntimeError("dashboard login did not complete")
    with client.open(base + "/api/v1/status", timeout=5) as result:
        status = json.load(result)
    if not (status["mode"].startswith("SIMULATION") and status["steps"] > 0
            and status["safety"]["monitoring_fresh"] and status["safety"]["physical_feedback"] is False):
        raise RuntimeError("unexpected software deployment status")
    return {"ready": True, "authenticated": True, "mode": status["mode"], "steps": status["steps"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:5000")
    parser.add_argument("--username", default="smoke-user")
    # Deliberately a test-fixture-only password; never use with real deployments.
    parser.add_argument("--password", default="local-fixture-password")
    args = parser.parse_args()
    print(json.dumps(smoke(args.url, args.username, args.password), sort_keys=True))


if __name__ == "__main__":
    main()
