"""lizard.browsers with httpx stubbed: what goes out, what comes back. No network."""
from __future__ import annotations

import json

import httpx
import pytest

from lizard import Browser, BrowserDownload, BrowserLimits, BrowserProxy, BrowserUpload, ConflictError, Lizard, LizardError, NotFoundError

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
        if isinstance(body, bytes):
            return httpx.Response(status, content=body, headers={"Content-Type": "application/octet-stream"})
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


def test_create_sends_the_size_big_included(server):
    server["responses"] = [(201, {**BROWSER, "size": "big"})]
    b = Lizard(**CONFIG).browsers.create(size="big")
    assert body(server["calls"][0]) == {"size": "big"}
    assert b.size == "big"


def test_create_waits_at_least_150_seconds(server):
    server["responses"] = [(201, BROWSER)]
    Lizard(**CONFIG).browsers.create()
    assert server["calls"][0].extensions["timeout"]["read"] >= 150


def test_keeps_zero_and_false(server):
    server["responses"] = [(201, BROWSER)]
    Lizard(**CONFIG).browsers.create(timeout_minutes=0, solve_captchas=False, viewport={"width": 1280, "height": 800})
    assert body(server["calls"][0]) == {"timeoutMinutes": 0, "solveCaptchas": False, "viewport": {"width": 1280, "height": 800}}


def test_names_an_environment_only_when_given_one(server):
    server["responses"] = [(201, BROWSER), (201, BROWSER)]
    lizard = Lizard(**CONFIG)
    lizard.browsers.create(environment="staging")
    lizard.browsers.create()
    assert [body(c) for c in server["calls"]] == [{"environment": "staging"}, {}]


def test_sends_the_agents_it_is_given_an_empty_list_too(server):
    server["responses"] = [(201, BROWSER), (201, BROWSER)]
    lizard = Lizard(**CONFIG)
    lizard.browsers.create(agents=["claude"])
    lizard.browsers.create(agents=[])
    assert [body(c) for c in server["calls"]] == [{"agents": ["claude"]}, {"agents": []}]


def test_viewport_switches_and_no_proxy(server):
    server["responses"] = [(201, {**BROWSER, "country": None, "fixedViewport": False, "allowResizing": True}), (201, BROWSER)]
    lizard = Lizard(**CONFIG)
    b = lizard.browsers.create(country=None, profile="linkedin", fixed_viewport=False, allow_resizing=True)
    assert body(server["calls"][0]) == {"country": None, "profile": "linkedin", "fixedViewport": False, "allowResizing": True}
    assert b.fixed_viewport is False and b.allow_resizing is True
    lizard.browsers.create(profile="linkedin")
    assert body(server["calls"][1]) == {"profile": "linkedin"}


def test_uses_the_clients_project(server, monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(
        200, json=[{"id": "p_abc", "name": "My Project", "slug": "my-project"}], request=httpx.Request("GET", url)))
    server["responses"] = [(201, BROWSER), (201, {"id": "bprof_2", "name": "x"})]
    lizard = Lizard(project="my-project", api_key="liz_secret_key", api_url="https://browsers-project.invalid")
    lizard.browsers.create()
    lizard.browsers.profiles.create()
    assert [body(c) for c in server["calls"]] == [{"projectId": "p_abc"}, {"projectId": "p_abc"}]


def test_profile_names_are_looked_up_in_the_clients_project(server, monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(
        200, json=[{"id": "p_abc", "name": "My Project", "slug": "my-project"}], request=httpx.Request("GET", url)))
    server["responses"] = [(200, {"id": "bprof_1", "name": "shop"})] * 5
    profiles = Lizard(project="my-project", api_key=CONFIG["api_key"], api_url="https://browsers-names.invalid").browsers.profiles
    profiles.get("shop")
    profiles.rename("shop", "shop-2")
    profiles.delete("shop")
    profiles.get("shop", project_id="p2")
    profiles.get("bprof_1")
    assert [f"{c.method} {c.url.raw_path.decode()}" for c in server["calls"]] == [
        "GET /api/browser-profiles/shop?projectId=p_abc", "PATCH /api/browser-profiles/shop?projectId=p_abc",
        "DELETE /api/browser-profiles/shop?projectId=p_abc", "GET /api/browser-profiles/shop?projectId=p2", "GET /api/browser-profiles/bprof_1",
    ]


def test_a_profile_name_with_a_slash_is_found_by_its_id(server):
    server["responses"] = [
        (200, {"profiles": [{"id": "bprof_7", "name": "team/shop"}], "nextCursor": None}), (200, {"id": "bprof_7", "name": "team/shop"}),
        (200, {"profiles": [], "nextCursor": None}),
    ]
    profiles = Lizard(**CONFIG).browsers.profiles
    assert profiles.get("Team/shop").id == "bprof_7"
    assert [c.url.raw_path.decode() for c in server["calls"]] == ["/api/browser-profiles?query=Team%2Fshop", "/api/browser-profiles/bprof_7"]
    with pytest.raises(NotFoundError) as e:
        profiles.delete("no/such")
    assert (e.value.status_code, e.value.code, len(server["calls"])) == (404, "PROFILE_NOT_FOUND", 3)


def test_update_a_profiles_place(server):
    server["responses"] = [(200, {"id": "bprof_1", "name": "shop", "lastLocation": {"mode": "direct", "country": None, "city": None}})] * 2
    profiles = Lizard(**CONFIG).browsers.profiles
    assert profiles.update("bprof_1", country="de", city="Berlin").last_location["mode"] == "direct"
    profiles.update("bprof_1", country=None)
    assert [body(c) for c in server["calls"]] == [{"country": "de", "city": "Berlin"}, {"country": None}]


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


DESK = "https://browsers.test.invalid/vnc?token=desk-token-789"
FULL = {**BROWSER, "desktopUrl": DESK, "metadata": {"job": "crawl-42"}, "durationSeconds": 125, "browserCost": 0.0017,
        "city": "Berlin", "proxyBytes": 1073741824, "proxyCost": 3}


def test_create_sends_metadata_and_idempotency_key(server):
    server["responses"] = [(200, FULL)]
    b = Lizard(**CONFIG).browsers.create(metadata={"job": "crawl-42"}, idempotency_key="crawl-42")
    call = server["calls"][0]
    assert body(call) == {"metadata": {"job": "crawl-42"}}
    assert call.headers["Idempotency-Key"] == "crawl-42"
    assert call.headers["X-API-Key"] == "liz_secret_key"
    assert b.desktop_url == DESK and b.metadata == {"job": "crawl-42"}
    assert b.duration_seconds == 125 and b.browser_cost == 0.0017
    assert b.city == "Berlin" and b.proxy_bytes == 1073741824 and b.proxy_cost == 3
    assert "desk-token-789" not in repr(b)


def test_create_without_key_sends_no_header_and_old_servers_still_parse(server):
    server["responses"] = [(201, BROWSER)]
    b = Lizard(**CONFIG).browsers.create()
    assert "Idempotency-Key" not in server["calls"][0].headers
    assert b.metadata == {} and b.desktop_url is None


def test_list_filters_and_page(server):
    server["responses"] = [(200, {"browsers": [FULL], "nextCursor": "C1"})]
    items, nxt = Lizard(**CONFIG).browsers.list_page(status="running", metadata={"job": None, "team": "growth"}, limit=5, cursor="C0")
    url = server["calls"][0].url
    assert url.path == "/api/browsers"
    assert url.params.get_list("metadata") == ["job", "team=growth"]
    assert url.params["status"] == "running" and url.params["limit"] == "5" and url.params["cursor"] == "C0"
    assert nxt == "C1" and items[0].id == "brw_1"


def test_list_reads_an_older_plain_list(server):
    server["responses"] = [(200, [BROWSER])]
    assert [b.id for b in Lizard(**CONFIG).browsers.list(metadata=["job=1"])] == ["brw_1"]
    assert server["calls"][0].url.params.get_list("metadata") == ["job=1"]


def test_iterate_follows_cursors(server):
    server["responses"] = [(200, {"browsers": [BROWSER], "nextCursor": "C1"}), (200, {"browsers": [{**BROWSER, "id": "brw_2"}], "nextCursor": None})]
    assert [b.id for b in Lizard(**CONFIG).browsers.iterate(status="all")] == ["brw_1", "brw_2"]
    assert server["calls"][1].url.params["cursor"] == "C1"
    assert server["calls"][1].url.params["status"] == "all"


def test_iterate_stops_on_a_repeated_cursor(server):
    server["responses"] = [(200, {"browsers": [BROWSER], "nextCursor": "C1"}), (200, {"browsers": [BROWSER], "nextCursor": "C1"})]
    assert len(list(Lizard(**CONFIG).browsers.iterate())) == 2


def test_proxy_get_set_rotate(server):
    info = {"mode": "lizard", "country": "us", "proxy": "lizard:us:x", "exitIp": "203.0.113.7"}
    server["responses"] = [(200, FULL), (200, info), (200, {**FULL, "country": "de"}), (200, FULL), (200, FULL)]
    lizard = Lizard(**CONFIG)
    b = lizard.browsers.get("brw_1")
    p = b.get_proxy()
    assert isinstance(p, BrowserProxy) and p.exit_ip == "203.0.113.7" and p.mode == "lizard"
    assert b.set_proxy(country="de") is b and b.country == "de"
    assert server["calls"][2].method == "PATCH" and server["calls"][2].url.path == "/api/browsers/brw_1/proxy"
    assert body(server["calls"][2]) == {"country": "de"}
    b.rotate_proxy()
    assert body(server["calls"][3]) == {"rotate": True}
    lizard.browsers.set_proxy("brw_1", direct=True)
    assert body(server["calls"][4]) == {"mode": "direct"}
    with pytest.raises(ValueError, match="exactly one"):
        lizard.browsers.set_proxy("brw_1", rotate=True, country="de")
    with pytest.raises(ValueError):
        lizard.browsers.set_proxy("brw_1", rotate=True, city="Berlin")
    with pytest.raises(ValueError):
        lizard.browsers.set_proxy("brw_1")
    assert len(server["calls"]) == 5


def test_downloads_download_upload(server):
    server["responses"] = [
        (200, {"files": [{"name": "a b.pdf", "size": 3, "modifiedAt": "2026-12-21T00:00:00Z"}]}),
        (200, b"\x00\xff\x07"),
        (201, {"path": "/root/Uploads/x.txt", "name": "x.txt", "size": 5}),
    ]
    api = Lizard(**CONFIG).browsers
    assert api.downloads("brw_1") == [BrowserDownload(name="a b.pdf", size=3, modified_at="2026-12-21T00:00:00Z")]
    assert api.download("brw_1", "a b.pdf") == b"\x00\xff\x07"
    assert server["calls"][1].url.raw_path == b"/api/browsers/brw_1/downloads/a%20b.pdf"
    up = api.upload("brw_1", "x.txt", "hello")
    assert up == BrowserUpload(path="/root/Uploads/x.txt", name="x.txt", size=5)
    assert body(server["calls"][2]) == {"name": "x.txt", "content": "aGVsbG8="}


def test_missing_download_and_oversized_upload(server):
    server["responses"] = [(404, {"code": "DOWNLOAD_NOT_FOUND", "error": "No download named x"})]
    with pytest.raises(NotFoundError) as err:
        Lizard(**CONFIG).browsers.download("brw_1", "x")
    assert err.value.code == "DOWNLOAD_NOT_FOUND"
    with pytest.raises(ValueError, match="at most"):
        Lizard(**CONFIG).browsers.upload("brw_1", "big", b"\0" * (25 * 1024 * 1024 + 1))
    assert len(server["calls"]) == 1


def test_limits_and_profile_search(server):
    prof = {"id": "bprof_1", "name": "shop", "projectId": "p1"}
    server["responses"] = [
        (200, {"running": 1, "runningLimit": None, "unit": "vcpu", "vcpuLimit": 60}),
        (200, {"profiles": [prof], "nextCursor": "P1"}),
        (200, {"profiles": [{**prof, "id": "bprof_2"}], "nextCursor": None}),
        (200, {"profiles": [prof]}),
    ]
    api = Lizard(**CONFIG).browsers
    assert api.limits(project_id="p1") == BrowserLimits(running=1, running_limit=None, unit="vcpu", vcpu_limit=60)
    assert server["calls"][0].url.params["projectId"] == "p1"
    assert [p.id for p in api.profiles.iterate(query="sh", limit=1)] == ["bprof_1", "bprof_2"]
    assert server["calls"][2].url.params["cursor"] == "P1" and server["calls"][2].url.params["query"] == "sh"
    assert [p.name for p in api.profiles.list(query="sh")] == ["shop"]
