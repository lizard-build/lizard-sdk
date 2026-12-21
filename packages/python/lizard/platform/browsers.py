"""Lizard Browsers: Chrome in the cloud, driven over the Chrome DevTools Protocol."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Literal

from .client import query, segment

if TYPE_CHECKING:
    from .client import PlatformClient

BrowserSize = Literal["small", "medium", "large"]

#: A browser start answers only once Chrome is running (10-20 s), so it gets a longer timeout.
_CREATE_TIMEOUT_S = 150


@dataclass
class Browser:
    """A browser. ``stop()`` stops it and saves its profile; as a context manager
    (``with lizard.browsers.create(...) as browser:``) it is stopped on exit.

    ``cdp_url`` and ``live_url`` carry access tokens: treat them like passwords. They are
    left out of ``repr()``, so printing a browser does not show them.
    """

    #: ``brw_...``
    id: str
    #: ``starting``, ``running``, ``stopping``, ``stopped`` or ``failed``.
    status: str
    region: str | None = None
    #: ``small``, ``medium`` or ``large``.
    size: str | None = None
    #: Two-letter country of the residential proxy, or None.
    country: str | None = None
    #: The proxy's display name (never its password), or None.
    proxy: str | None = None
    profile_id: str | None = None
    profile_name: str | None = None
    solve_captchas: bool = True
    #: ``{"width": ..., "height": ...}`` or None.
    viewport: dict | None = None
    #: The Chrome DevTools Protocol WebSocket URL (``wss://...``), with an access token.
    #: Playwright: ``chromium.connect_over_cdp(cdp_url)``.
    cdp_url: str | None = field(default=None, repr=False)
    #: A page that shows the browser live, with an access token.
    live_url: str | None = field(default=None, repr=False)
    created_at: str | None = None
    stopped_at: str | None = None
    #: When the browser stops by itself, or None for no limit.
    expires_at: str | None = None
    #: USD per hour while it runs, proxy traffic not included.
    price_per_hour: float | None = None
    #: Why it failed, when ``status`` is ``failed``.
    error: str | None = None
    # Not a dataclass field: the client (and its API key) stays out of repr(), ==, asdict().
    _api: ClassVar["BrowsersAPI | None"] = None

    @classmethod
    def _from_dict(cls, d: dict, api: "BrowsersAPI | None" = None) -> "Browser":
        browser = cls(
            id=d["id"],
            status=d.get("status", ""),
            region=d.get("region"),
            size=d.get("size"),
            country=d.get("country"),
            proxy=d.get("proxy"),
            profile_id=d.get("profileId"),
            profile_name=d.get("profileName"),
            solve_captchas=bool(d.get("solveCaptchas", True)),
            viewport=d.get("viewport"),
            cdp_url=d.get("cdpUrl"),
            live_url=d.get("liveUrl"),
            created_at=d.get("createdAt"),
            stopped_at=d.get("stoppedAt"),
            expires_at=d.get("expiresAt"),
            price_per_hour=d.get("pricePerHour"),
            error=d.get("error"),
        )
        browser._api = api  # type: ignore[misc]
        return browser

    def stop(self) -> dict:
        """Stop this browser, saving its profile first (can take ~10 s).

        Returns ``{"id": ..., "status": "stopped"}``.
        """
        if self._api is None:
            raise RuntimeError("This Browser was not returned by a client; call lizard.browsers.stop(id)")
        result = self._api.stop(self.id)
        self.status = (result or {}).get("status", "stopped")
        return result

    def __enter__(self) -> "Browser":
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop()


@dataclass
class BrowserCountry:
    #: Two-letter country code, e.g. ``us``.
    code: str
    name: str


@dataclass
class BrowserCountries:
    countries: list[BrowserCountry]
    #: USD per GB of residential proxy traffic.
    proxy_price_per_gb: float | None = None
    #: False when residential proxies are not available right now.
    proxies_available: bool = False

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserCountries":
        return cls(
            countries=[BrowserCountry(code=c["code"], name=c.get("name", c["code"])) for c in d.get("countries") or []],
            proxy_price_per_gb=d.get("proxyPricePerGb"),
            proxies_available=bool(d.get("proxiesAvailable")),
        )


@dataclass
class BrowserProfile:
    """Cookies, logins and local storage kept between browsers."""

    #: ``bprof_...``
    id: str
    name: str
    project_id: str | None = None
    region: str | None = None
    created_at: str | None = None
    last_used_at: str | None = None
    #: The id of the running browser using this profile, or None.
    in_use_by: str | None = None

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserProfile":
        return cls(
            id=d["id"],
            name=d["name"],
            project_id=d.get("projectId"),
            region=d.get("region"),
            created_at=d.get("createdAt"),
            last_used_at=d.get("lastUsedAt"),
            in_use_by=d.get("inUseBy"),
        )


def _no_project() -> str | None:
    return None


class BrowserProfilesAPI:
    """Browser profiles: cookies, logins and local storage kept between browsers.
    Reached as ``lizard.browsers.profiles``."""

    def __init__(self, client: "PlatformClient", default_project_id: Callable[[], str | None] = _no_project) -> None:
        self._client = client
        self._default_project_id = default_project_id

    def list(self, *, project_id: str | None = None) -> list[BrowserProfile]:
        """List profiles, optionally of one project."""
        body = self._client.get(query("/api/browser-profiles", projectId=project_id))
        return [BrowserProfile._from_dict(p) for p in (body or {}).get("profiles") or []]

    def create(self, *, name: str | None = None, project_id: str | None = None) -> BrowserProfile:
        """Create a profile. No name: a random one such as ``calm-otter``."""
        project_id = project_id if project_id is not None else self._default_project_id()
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if project_id is not None:
            body["projectId"] = project_id
        return BrowserProfile._from_dict(self._client.post("/api/browser-profiles", body))

    def get(self, ref: str) -> BrowserProfile:
        """A profile by id (``bprof_...``) or name."""
        return BrowserProfile._from_dict(self._client.get(f"/api/browser-profiles/{segment(ref)}"))

    def rename(self, ref: str, name: str) -> BrowserProfile:
        """Rename a profile (by id or name)."""
        return BrowserProfile._from_dict(self._client.patch(f"/api/browser-profiles/{segment(ref)}", {"name": name}))

    def delete(self, ref: str) -> None:
        """Delete a profile (by id or name) and everything saved in it."""
        self._client.delete(f"/api/browser-profiles/{segment(ref)}")


class BrowsersAPI:
    """
    Lizard Browsers: Chrome in the cloud that your code drives over the Chrome DevTools
    Protocol, with residential proxies, saved profiles and CAPTCHA solving. New browsers
    and profiles go to the client's ``project`` when one is set::

        from playwright.sync_api import sync_playwright

        with lizard.browsers.create(country="us", profile="new") as browser, sync_playwright() as p:
            chrome = p.chromium.connect_over_cdp(browser.cdp_url)
            context = chrome.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://example.com")
            print(page.title())
        # the browser is stopped here and its profile saved
    """

    def __init__(self, client: "PlatformClient", default_project_id: Callable[[], str | None] = _no_project) -> None:
        self._client = client
        self._default_project_id = default_project_id
        #: Profiles: cookies, logins and local storage kept between browsers.
        self.profiles = BrowserProfilesAPI(client, default_project_id)

    def create(
        self,
        *,
        project_id: str | None = None,
        country: str | None = None,
        proxy: str | None = None,
        profile: str | None = None,
        size: BrowserSize | None = None,
        timeout_minutes: int | None = None,
        solve_captchas: bool | None = None,
        viewport: dict | None = None,
    ) -> Browser:
        """Start a browser. Returns once Chrome is running (usually 10-20 s).

        :param project_id: The project it belongs to. Defaults to the client's ``project``.
        :param country: Two-letter country code: browse through a residential proxy there.
        :param proxy: Your own proxy, e.g. ``http://user:pass@host:port``. Stored encrypted;
            shown without its password.
        :param profile: A profile id (``bprof_...``) or name, or ``"new"`` for a new profile
            with a random name. One running browser per profile.
        :param size: ``"small"``, ``"medium"`` (default) or ``"large"``.
        :param timeout_minutes: Stop after this many minutes (default 60; ``0`` = no limit).
        :param solve_captchas: Solve CAPTCHAs automatically (default True).
        :param viewport: ``{"width": 1280, "height": 800}``.

        Errors carry the server's ``code``: ``PROFILE_IN_USE`` (409), ``PROFILE_NOT_FOUND``
        (404), ``PROFILE_NAME_TAKEN`` (409), ``BROWSER_START_FAILED`` (502),
        ``PROXY_NOT_CONFIGURED`` (503).
        """
        project_id = project_id if project_id is not None else self._default_project_id()
        body: dict[str, Any] = {}
        for key, value in (
            ("projectId", project_id), ("country", country), ("proxy", proxy), ("profile", profile),
            ("size", size), ("timeoutMinutes", timeout_minutes), ("solveCaptchas", solve_captchas),
            ("viewport", viewport),
        ):
            if value is not None:
                body[key] = value
        return Browser._from_dict(self._client.post("/api/browsers", body, timeout=_CREATE_TIMEOUT_S), self)

    def list(self, *, project_id: str | None = None) -> list[Browser]:
        """List browsers, optionally of one project."""
        body = self._client.get(query("/api/browsers", projectId=project_id))
        return [Browser._from_dict(b, self) for b in (body or {}).get("browsers") or []]

    def get(self, browser_id: str) -> Browser:
        """A browser by id."""
        return Browser._from_dict(self._client.get(f"/api/browsers/{segment(browser_id)}"), self)

    def stop(self, browser_id: str) -> dict:
        """Stop a browser, saving its profile first (can take ~10 s).

        Returns ``{"id": ..., "status": "stopped"}``.
        """
        return self._client.delete(f"/api/browsers/{segment(browser_id)}")

    def countries(self) -> BrowserCountries:
        """Countries residential proxies can browse from, and the proxy price."""
        return BrowserCountries._from_dict(self._client.get("/api/browsers/countries"))
