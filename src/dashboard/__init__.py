"""Flask admin dashboard (WBS 8.x): monitoring, alerts, logs, configuration, access control.

Security: hashed passwords, session cookies (HttpOnly, SameSite=Lax), CSRF token on every POST,
login lockout, role checks (viewer / admin), strict Content-Security-Policy (no inline scripts),
no default account. It speaks plain HTTP: keep it on localhost, or put it behind a TLS reverse
proxy / VPN before exposing it on a network.
"""
from __future__ import annotations

import hmac
import os
import secrets
import time
import tempfile
from pathlib import Path
from datetime import timedelta
from functools import wraps
from urllib.parse import unquote

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for)

from src import runtime_config
from src.dashboard.api import is_versioned_api, register_api

LOCK_AFTER, LOCK_SECONDS = 5, 60


def _strong_secret(value: str) -> str:
    if not 32 <= len(value) <= 4096:
        raise ValueError("dashboard secret must contain 32–4096 characters")
    return value


def _read_secret(path: Path) -> str:
    with path.open(encoding="utf-8") as handle:
        return _strong_secret(handle.read(4097).strip())


def load_secret_key(path: str = "data/secret_key") -> str:
    direct = os.environ.get("HAZARD_SECRET")
    mounted = os.environ.get("HAZARD_SECRET_FILE")
    if direct is not None and mounted is not None:
        raise ValueError("configure only HAZARD_SECRET or HAZARD_SECRET_FILE")
    if direct is not None:
        return _strong_secret(direct)
    if mounted is not None:
        if not mounted:
            raise ValueError("HAZARD_SECRET_FILE cannot be empty")
        return _read_secret(Path(mounted))

    target = Path(path)
    if target.exists():
        return _read_secret(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32)
    fd, name = tempfile.mkstemp(prefix=".secret-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(key)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            # No partial or overwritten key, even with concurrent startup.
            os.link(name, target)
        except FileExistsError:
            return _read_secret(target)
        return key
    finally:
        Path(name).unlink(missing_ok=True)


def create_app(system, live, users, secret_key: str, runner=None,
               runtime_config_path: str = "data/runtime_config.json", clock=time.time,
               hub=None, monitor=None, people=None, face_engine=None, zones=None, notifier=None,
               notify_notes=None, ingest=None, device_key=None, *, secure_cookie: bool = False) -> Flask:
    app = Flask(__name__)
    app.secret_key = secret_key
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=secure_cookie,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8), MAX_CONTENT_LENGTH=20 * 1024 * 1024)
    attempts = {}                                  # ip -> [fail_count, locked_until]
    storage = system.storage

    # ------------------------------------------------------------ helpers
    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    def fmt_time(ts):
        try:
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
        except (TypeError, ValueError, OverflowError, OSError):
            return str(ts)

    def fmt_cell(value, column=""):
        if column == "ts":
            return fmt_time(value)
        if isinstance(value, float):
            return f"{value:.3f}"
        return "" if value is None else value

    app.jinja_env.filters["dt"] = fmt_time
    app.jinja_env.filters["cell"] = fmt_cell

    def is_api() -> bool:
        return request.path.startswith("/api/")

    def login_required(fn):
        @wraps(fn)
        def wrapper(*a, **k):
            username, tag = session.get("user"), session.get("auth_tag")
            identity = users.session_identity(username, secret_key) if isinstance(username, str) else None
            if (identity is None or not isinstance(tag, str)
                    or not hmac.compare_digest(tag.encode(), identity["session_tag"].encode())):
                session.clear()
                if is_api():
                    return jsonify(error="authentication required"), 401
                return redirect(url_for("login", next=request.path))
            session["role"] = identity["role"]
            return fn(*a, **k)
        return wrapper

    def admin_required(fn):
        @wraps(fn)
        @login_required
        def wrapper(*a, **k):
            if session.get("role") != "admin":
                if is_api():
                    return jsonify(error="admin role required"), 403
                abort(403)
            return fn(*a, **k)
        return wrapper

    @app.before_request
    def csrf_protect():
        # Only the actual device view uses a bearer key instead of CSRF.
        # An unmatched v1 request cannot invoke a mutation; preserve its 404/405.
        if (request.method == "POST" and request.endpoint != "api_ingest"
                and not (is_versioned_api() and request.routing_exception is not None)):
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf", "")
            if not sent or not isinstance(expected, str) or not hmac.compare_digest(sent.encode(), expected.encode()):
                abort(400, "CSRF token missing or invalid")

    @app.after_request
    def headers(resp):
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self'; "
                                                   "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if not request.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", code=403, message="Your role does not allow this action."), 403

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, message=getattr(e, "description", "Bad request")), 400

    def notify_status() -> dict:
        return {"notes": list(notify_notes or []), "stats": dict(notifier.stats) if hasattr(notifier, "stats") else None,
                "enabled": notifier is not None}

    # ------------------------------------------------------------ auth
    @app.route("/login", methods=["GET", "POST"])
    def login():
        no_users = not users.list()
        if request.method == "POST":
            ip = request.remote_addr or "?"
            fails, locked_until = attempts.get(ip, [0, 0.0])
            if locked_until > clock():
                return render_template("login.html", no_users=no_users,
                                       error="Too many failed attempts. Try again in a minute."), 429
            user = users.verify(request.form.get("username", ""), request.form.get("password", ""), session_secret=secret_key)
            if user is None:
                fails += 1
                attempts[ip] = [fails, clock() + LOCK_SECONDS if fails >= LOCK_AFTER else 0.0]
                if fails >= LOCK_AFTER:
                    attempts[ip][0] = 0
                storage.log_system("login_failed", f"user={request.form.get('username', '')[:32]} ip={ip}")
                return render_template("login.html", no_users=no_users, error="Invalid username or password."), 401
            attempts.pop(ip, None)
            session.clear()
            session.permanent = True
            session.update(user=user["username"], role=user["role"], auth_tag=user["session_tag"], csrf=secrets.token_hex(16))
            storage.log_system("login", f"user={user['username']} role={user['role']}")
            nxt = request.args.get("next", "/")
            decoded = unquote(nxt)
            if (not nxt.startswith("/") or decoded.startswith("//") or "\\" in decoded
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded)):
                nxt = "/"
            return redirect(nxt)
        return render_template("login.html", no_users=no_users, error=None)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ------------------------------------------------------------ pages
    @app.route("/")
    @login_required
    def dashboard():
        return render_template("dashboard.html")

    @app.route("/alerts")
    @login_required
    def alerts():
        return render_template("alerts.html", alerts=storage.recent_alerts(200),
                               active=len(storage.recent_alerts(500, active_only=True)))

    @app.route("/alerts/<int:alert_id>/ack", methods=["POST"])
    @admin_required
    def ack(alert_id):
        if storage.acknowledge_alert(alert_id):
            storage.log_system("alert_ack", f"id={alert_id} by={session['user']}")
            flash(f"Alert {alert_id} acknowledged.", "ok")
        else:
            flash("Alert not found or already acknowledged.", "error")
        return redirect(url_for("alerts"))

    @app.route("/logs")
    @login_required
    def logs():
        kind = request.args.get("kind", "events")
        n = min(max(request.args.get("n", 100, type=int), 1), 500)
        fetch = {"readings": storage.recent_readings, "events": storage.recent_events,
                 "system": storage.recent_system, "people": storage.recent_people_events}
        if kind not in fetch:
            abort(400, "unknown log kind")
        rows = fetch[kind](n)
        return render_template("logs.html", kind=kind, n=n, rows=rows,
                               columns=list(rows[0].keys()) if rows else [])

    @app.route("/config", methods=["GET", "POST"])
    @login_required
    def config_page():
        if request.method == "POST":
            if session.get("role") != "admin":
                abort(403)
            values = {k: request.form[k] for k in runtime_config.TUNABLES if k in request.form}
            changed, errors = runtime_config.update(values, system.responder, path=runtime_config_path)
            if errors:
                for e in errors:
                    flash(e, "error")
            else:
                if changed:
                    detail = "; ".join(f"{k}: {o} -> {n}" for k, (o, n) in changed.items())
                    storage.log_system("config_change", f"by={session['user']} {detail}")
                    flash("Saved: " + detail, "ok")
                else:
                    flash("No changes.", "ok")
            return redirect(url_for("config_page"))
        return render_template("config.html", notify=notify_status(), tunables=runtime_config.TUNABLES,
                               values=runtime_config.current(), is_admin=session.get("role") == "admin")

    @app.route("/control/reset", methods=["POST"])
    @admin_required
    def reset_latch():
        if not live.crashed and (runner is None or runner.is_alive()) and system.reset_latch():
            storage.log_system("relay_reset", f"by={session['user']}")
            flash("Enable command accepted by adapter; physical relay state is unverified.", "ok")
        else:
            flash("Reset refused: requires active monitoring, a fresh completed SAFE cycle, and an accepted shutdown command.", "error")
        return redirect(url_for("dashboard"))

    register_api(app, system, live, login_required, runner=runner, monitor=monitor,
                 hub=hub, ingest=ingest, device_key=device_key)

    from types import SimpleNamespace
    from src.dashboard.extra import register
    register(app, SimpleNamespace(login_required=login_required, admin_required=admin_required, storage=storage,
                                  users=users, hub=hub, monitor=monitor, people=people, face_engine=face_engine,
                                  zones=zones, notifier=notifier))
    return app


def serve(app, host: str, port: int) -> None:
    if host not in ("127.0.0.1", "localhost"):
        print("WARNING: dashboard is plain HTTP. Put it behind a TLS reverse proxy or VPN before exposing it.")
    try:
        from waitress import serve as wserve
        wserve(app, host=host, port=port, threads=16)
    except ImportError:
        app.run(host=host, port=port, threaded=True, debug=False)
