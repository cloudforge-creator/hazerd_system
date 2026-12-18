"""JSON API v1 and legacy aliases.

Each pair shares the same view function and authentication path. Administrative
actions remain CSRF-protected browser forms, not new JSON control endpoints.
"""
from __future__ import annotations

import hmac
import json
import time
from http import HTTPStatus
from pathlib import Path

from flask import Flask, abort, jsonify, request

API_VERSION = "1"
API_PREFIX = "/api/v1"
MAX_INGEST_BYTES = 1024
SENSOR_KEYS = frozenset({"gas", "temp", "hum", "flame"})


def is_versioned_api() -> bool:
    return request.path == API_PREFIX or request.path.startswith(API_PREFIX + "/")


def register_api(app: Flask, system, live, login_required, *, runner=None,
                 monitor=None, hub=None, ingest=None, device_key: str | None = None) -> None:
    storage = system.storage
    last_denied = {"t": 0.0}
    # Public metadata only, never populate the document from real system state.
    spec = json.loads(Path(__file__).with_name("openapi.json").read_text(encoding="utf-8"))

    @app.after_request
    def version_headers(response):
        if is_versioned_api():
            response.headers["X-API-Version"] = API_VERSION
            # Normalize framework-generated errors while preserving their status
            # and other headers (in particular Allow for method-not-allowed).
            if response.status_code >= 400 and not response.is_json:
                response.set_data(app.json.dumps({"error": HTTPStatus(response.status_code).phrase}))
                response.content_type = "application/json"
        return response

    def snapshot() -> dict:
        with live.lock:
            r, d, ex = live.reading, live.decision, list(live.executed)
            steps, errors, last_error, crashed = live.steps, live.errors, live.last_error, live.crashed
        resp = system.responder
        out = {"level": d.level.value if d else None, "score": d.score if d else None,
               "predicted_score": d.predicted_score if d else None,
               "early_warning": bool(d.early_warning) if d else False,
               "degraded": bool(d.degraded) if d else False,
               "reasons": list(d.reasons) if d else [], "actions": list(d.actions) if d else [],
               "executed": ex, "mode": live.mode, "ai": live.ai,
               "relay": resp.relay_status,
               "safety": {"relay_command": resp.relay_command, "shutdown_latched": resp.relay_latched,
                          "physical_feedback": False, "transport_inhibited": bool(getattr(system.reader, "inhibited", False)),
                          "reset_eligible": not crashed
                          and (runner is None or runner.is_alive()) and system.can_reset(),
                          "monitoring_fresh": system.monitoring_fresh(),
                          "response_errors": resp.failure_count,
                          "last_response_error": resp.last_failure,
                          "runner_stalled": bool(runner and getattr(runner, "stalled", lambda: False)())},
               "buzzer": "ON" if resp.buzzer_on else "OFF",
               "uptime_s": round(time.time() - live.started, 1), "steps": steps, "errors": errors,
               "last_error": last_error, "crashed": crashed,
               "runner_alive": bool(runner.is_alive()) if runner else None,
               "reading": None, "reading_age_s": None}
        if r:
            out["reading"] = {"gas_raw": r.gas_raw, "temperature": r.temperature, "humidity": r.humidity,
                              "flame": r.flame, "faults": list(r.faults), "source": r.source}
            out["reading_age_s"] = round(max(0.0, time.time() - r.timestamp), 1) if r.source != "simulation" else 0.0
        return out

    @app.get("/api/status")
    @app.get(API_PREFIX + "/status")
    @login_required
    def api_status():
        return jsonify(snapshot())

    @app.get("/api/history")
    @app.get(API_PREFIX + "/history")
    @login_required
    def api_history():
        n = min(max(request.args.get("n", 120, type=int), 1), 1000)
        return jsonify(list(reversed(storage.recent_readings(n))))

    @app.get("/api/alerts")
    @app.get(API_PREFIX + "/alerts")
    @login_required
    def api_alerts():
        return jsonify(storage.recent_alerts(100, active_only=request.args.get("active") == "1"))

    @app.get("/api/people")
    @app.get(API_PREFIX + "/people")
    @login_required
    def api_people():
        return jsonify(people=monitor.snapshot() if monitor else [],
                       monitor=monitor.status() if monitor else None,
                       camera=hub.status() if hub else None)

    @app.get("/healthz")
    @app.get(API_PREFIX + "/health")
    def healthz():
        with live.lock:
            crashed = live.crashed
        ok = not crashed and (runner is None or (runner.is_alive() and not getattr(runner, "stalled", lambda: False)()))
        return jsonify(status="ok" if ok else "degraded"), (200 if ok else 503)

    @app.get("/readyz")
    @app.get(API_PREFIX + "/readiness")
    def readiness():
        # A public operational check, not a safety or hazard-level verdict.
        with live.lock:
            crashed, completed = live.crashed, live.steps > 0
        running = runner is None or (runner.is_alive() and not getattr(runner, "stalled", lambda: False)())
        ok = not crashed and running and completed and system.monitoring_fresh() and storage.ready()
        return jsonify(status="ready" if ok else "not_ready"), (200 if ok else 503)

    @app.get(API_PREFIX + "/openapi.json")
    def api_openapi():
        return jsonify(spec)

    @app.post("/api/ingest")
    @app.post(API_PREFIX + "/ingest")
    def api_ingest():
        if ingest is None or not device_key:
            abort(404)
        auth = request.headers.get("Authorization", "")
        # Bytes allow constant-time comparison even for a non-ASCII bad key;
        # compare_digest on non-ASCII str would instead raise a TypeError.
        if not auth.startswith("Bearer ") or not hmac.compare_digest(
            auth[7:].encode("utf-8"), device_key.encode("utf-8")
        ):
            if time.time() - last_denied["t"] > 60:
                last_denied["t"] = time.time()
                storage.log_system("ingest_denied", f"bad device key from {request.remote_addr}")
            return jsonify(error="unauthorized"), 401, {"WWW-Authenticate": "Bearer"}
        if (request.content_length or 0) > MAX_INGEST_BYTES:
            return jsonify(error="payload too large"), 413
        # Bound actual reads even if a WSGI server exposes a terminated stream
        # without Content-Length. Do not read or parse a multi-megabyte body.
        raw = request.stream.read(MAX_INGEST_BYTES + 1)
        if len(raw) > MAX_INGEST_BYTES:
            return jsonify(error="payload too large"), 413
        try:
            body = app.json.loads(raw) if request.is_json else None
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict) or not set(body) <= SENSOR_KEYS:
            return jsonify(error="expected a JSON object with gas, temp, hum, flame"), 400
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in body.values()):
            return jsonify(error="values must be numbers"), 400
        # Keep existing fail-aware parser behavior: missing and out-of-range
        # values enter the queue as readings with faults, not silent zeroes.
        reading = ingest.put(body)
        # In an actual HTTP-backed pipeline, a healthy web server must not
        # supply enable commands while monitoring is stale or this input faulty.
        safe_transport = (system.reader is not ingest or
                          (system.monitoring_fresh() and reading.valid))
        return jsonify(ok=True, commands=ingest.take_commands(safe_transport=safe_transport))
