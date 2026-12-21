"""lizard.browsers with httpx stubbed: what goes out, what comes back. No network."""
from __future__ import annotations

import json

import httpx
import pytest

from lizard import Browser, ConflictError, Lizard, LizardError, NotFoundError

CONFIG = {"api_key": "liz_secret_key", "api_url": "https://test.invalid"}
CDP = "wss://browsers.test.invalid/cdp?token=cdp-token-123"
LIVE = "https://browsers.test.invalid/live?token=live-token-456"
BROWSER = {
    "id": "brw_1", "status": "running", "region": "us-east-1", "size": "medium", "country": "us", "proxy": None,
    "profileId": "bprof_1", "profileName": "calm-otter", "solveCaptchas": True, "viewport": None,
    "cdpUrl": CDP, "liveUrl": LIVE, "createdAt": "2026-12-21T00:00:00Z", "stoppedAt": None, "expiresAt": None,
    "pricePerHour": 0.05,
}


@pytest.fixture
def server(monkeypatch):
    """Answer requests from a queue; record each request and its timeout."""
    state = {"responses": [], "calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"].append(request)
        status, body = state["responses"].pop(0)
        return httpx.Response(status, json=body)

    original = httpx.Client.__init__

    def init(self, *a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        original(self, *a, **kw)

    monkeypatch.setattr(httpx.Client, "__init__", init)
    return state


def body(request: httpx.Request):
    return json.loads(request.content) if request.content else None


def test_create_then_stop_with_context_manager(server):
    server["responses"] = [(201, BROWSER), (200, {"id": "brw_1", "status": "stopped"})]
    with Lizard(**CONFIG).browsers.create(country="us", profile="new") as b:
        assert isinstance(b, Browser)
        assert b.cdp_url == CDP
        assert b.profile_name == "calm-otter"
        assert len(server["calls"]) == 1
    create, stop = server["calls"]
    assert create.method == "POST" and create.url.path == "/api/browsers"
    assert body(create) == {"country": "us", "profile": "new"}
    assert stop.method == "DELETE" and stop.url.path == "/api/browsers/brw_1"
    assert b.status == "stopped"


def test_context_manager_stops_on_error(server):
    server["responses"] = [(201, BROWSER), (200, {"id": "brw_1", "status": "stopped"})]
    with pytest.raises(RuntimeError, match="boom"):
        with Lizard(**CONFIG).browsers.create():
            raise RuntimeError("boom")
    assert server["calls"][-1].method == "DELETE"


def test_create_waits_at_least_150_seconds(server):
    server["responses"] = [(201, BROWSER)]
    Lizard(**CONFIG).browsers.create()
    assert server["calls"][0].extensions["timeout"]["read"] >= 150


def test_keeps_zero_and_false(server):
    server["responses"] = [(201, BROWSER)]
    Lizard(**CONFIG).browsers.create(timeout_minutes=0, solve_captchas=False, viewport={"width": 1280, "height": 800})
    assert body(server["calls"][0]) == {"timeoutMinutes": 0, "solveCaptchas": False, "viewport": {"width": 1280, "height": 800}}


def test_uses_the_clients_project(server, monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(
        200, json=[{"id": "p_abc", "name": "My Project", "slug": "my-project"}], request=httpx.Request("GET", url)))
    server["responses"] = [(201, BROWSER), (201, {"id": "bprof_2", "name": "x"})]
    lizard = Lizard(project="my-project", api_key="liz_secret_key", api_url="https://browsers-project.invalid")
    lizard.browsers.create()
    lizard.browsers.profiles.create()
    assert [body(c) for c in server["calls"]] == [{"projectId": "p_abc"}, {"projectId": "p_abc"}]


def test_errors_carry_the_server_code_and_text_only(server):
    server["responses"] = [(409, {"code": "PROFILE_IN_USE", "error": "Profile calm-otter is in use"})]
    with pytest.raises(ConflictError) as err:
        Lizard(**CONFIG).browsers.create(profile="calm-otter")
    assert err.value.code == "PROFILE_IN_USE"
    assert str(err.value) == "Profile calm-otter is in use"

    server["responses"] = [(404, {"code": "PROFILE_NOT_FOUND", "error": "No profile named linkedin"})]
    with pytest.raises(NotFoundError):
        Lizard(**CONFIG).browsers.profiles.get("linkedin")

    server["responses"] = [(503, {"code": "PROXY_NOT_CONFIGURED", "error": "Residential proxies are not available"})]
    with pytest.raises(LizardError) as err:
        Lizard(**CONFIG).browsers.create(country="de")
    assert err.value.code == "PROXY_NOT_CONFIGURED"
    assert err.value.status_code == 503
    assert "liz_secret_key" not in str(err.value)


def test_repr_hides_token_urls_and_client(server):
    server["responses"] = [(200, {"browsers": [BROWSER]})]
    [b] = Lizard(**CONFIG).browsers.list()
    shown = repr(b)
    assert "brw_1" in shown
    for secret in ("cdp-token-123", "live-token-456", "liz_secret_key", "_api"):
        assert secret not in shown


def test_ids_and_names_are_url_encoded(server):
    server["responses"] = [(200, BROWSER), (200, {"id": "bprof_1", "name": "linkedin"})]
    lizard = Lizard(**CONFIG)
    lizard.browsers.get("../x?y")
    profile = lizard.browsers.profiles.rename("my profile", "linkedin")
    assert server["calls"][0].url.raw_path == b"/api/browsers/..%2Fx%3Fy"
    assert server["calls"][1].url.raw_path == b"/api/browser-profiles/my%20profile"
    assert body(server["calls"][1]) == {"name": "linkedin"}
    assert profile.name == "linkedin"


def test_countries(server):
    server["responses"] = [(200, {"countries": [{"code": "us", "name": "United States"}], "proxyPricePerGb": 4, "proxiesAvailable": True})]
    c = Lizard(**CONFIG).browsers.countries()
    assert c.countries[0].code == "us"
    assert c.proxy_price_per_gb == 4 and c.proxies_available is True
