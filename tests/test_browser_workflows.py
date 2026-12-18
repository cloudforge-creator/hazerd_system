"""Real Chromium workflows against a loopback-only simulated dashboard."""
from threading import Thread
from types import SimpleNamespace

import pytest
from werkzeug.serving import make_server

from src.dashboard import create_app
from src.pipeline import HazardSystem
from src.runner import LiveState
from src.simulator import SimulatedSensorReader
from src.storage import Storage
from src.users import UserStore

pytestmark = pytest.mark.browser


@pytest.fixture
def web(tmp_path):
    storage = Storage()
    reader = SimulatedSensorReader("gas_leak", dt=.5)
    commands = []
    reader.send = commands.append
    # A fixed test monotonic clock makes freshness independent of browser speed.
    system = HazardSystem(reader, storage=storage, monotonic=lambda: 1000.0)
    system.start()
    live = LiveState(mode="SIMULATION (browser test)")
    for _ in range(80):
        live.update(*system.step())
    users = UserStore(storage)
    users.create("boss", "test-admin-password", "admin")
    users.create("viewer", "test-viewer-password", "viewer")
    app = create_app(system, live, users, "browser-test-key",
                     runtime_config_path=str(tmp_path / "config.json"))
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}",
                              system=system, live=live, reader=reader,
                              users=users, storage=storage, commands=commands)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        system.stop()
        storage.close()


@pytest.fixture(scope="module")
def chromium():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(chromium):
    context = chromium.new_context()
    page = context.new_page()
    page.set_default_timeout(10000)
    try:
        yield page
    finally:
        context.close()


def sign_in(page, web, user, password):
    from playwright.sync_api import expect
    page.goto(web.url + "/")
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
    page.get_by_label("Username").fill(user)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("#level")).to_have_text("CRITICAL")


def test_admin_dashboard_alert_ack_and_safe_reset(page, web):
    from playwright.sync_api import expect
    sign_in(page, web, "boss", "test-admin-password")
    expect(page.locator("#relay")).to_contain_text("Shutdown accepted")
    expect(page.locator("#reset-eligibility")).to_have_text("Not eligible")
    initial = web.commands.count("RELAY:1")
    page.get_by_role("button", name="Request re-arm").click()
    expect(page.get_by_text("Reset refused:", exact=False)).to_be_visible()
    assert web.commands.count("RELAY:1") == initial
    page.get_by_role("link", name="Alerts", exact=True).click()
    before = len(web.storage.recent_alerts(50, active_only=True))
    page.get_by_role("button", name="Acknowledge").first.click()
    assert len(web.storage.recent_alerts(50, active_only=True)) == before - 1
    web.reader.scenario = "normal"
    for _ in range(40):
        web.live.update(*web.system.step())
    page.goto(web.url + "/")
    expect(page.locator("#level")).to_have_text("SAFE")
    expect(page.locator("#reset-eligibility")).to_contain_text("Eligible")
    page.get_by_role("button", name="Request re-arm").click()
    expect(page.get_by_text("Enable command accepted", exact=False)).to_be_visible()
    assert web.commands.count("RELAY:1") == initial + 1


def test_viewer_and_disabled_session_in_browser(page, web):
    from playwright.sync_api import expect
    sign_in(page, web, "viewer", "test-viewer-password")
    expect(page.get_by_role("button", name="Request re-arm")).to_have_count(0)
    page.get_by_role("link", name="Alerts", exact=True).click()
    expect(page.get_by_role("button", name="Acknowledge")).to_have_count(0)
    assert page.request.get(web.url + "/users").status == 403
    web.users.disable("viewer")
    assert page.request.get(web.url + "/api/v1/status").status == 401
    page.goto(web.url + "/")
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
