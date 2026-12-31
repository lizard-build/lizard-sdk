"""Lizard Browsers: Chrome in the cloud, driven over the Chrome DevTools Protocol."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Iterator, Literal, Mapping, Sequence, Union
from urllib.parse import urlencode

from ..errors import NotFoundError
from .client import query, segment

if TYPE_CHECKING:
    from .client import PlatformClient

BrowserSize = Literal["small", "medium", "large", "big"]

BrowserListStatus = Literal["running", "stopped", "all"]

#: Label filters for ``list()``: ``{"job": "crawl-42"}`` (that value), ``{"job": None}`` or
#: ``{"job": True}`` (has the key), or the API's own ``["job", "team=growth"]``. All must match.
MetadataFilter = Union[Mapping[str, Union[str, bool, None]], Sequence[str]]

class _Unset:
    def __repr__(self) -> str:
        return "<not given>"


#: ``create(country=None)`` means no proxy, so "not given" needs a value of its own.
_UNSET: Any = _Unset()

#: A browser start answers only once Chrome is running (2-15 s), so it gets a longer timeout.
_CREATE_TIMEOUT_S = 150

#: Uploads are at most 25 MB.
UPLOAD_MAX_BYTES = 25 * 1024 * 1024


def _metadata_values(metadata: MetadataFilter | None) -> list[str]:
    if not metadata:
        return []
    if isinstance(metadata, str):
        return [metadata]
    if isinstance(metadata, Mapping):
        return [k if v is None or v is True else f"{k}={v}" for k, v in metadata.items()]
    return list(metadata)


def _browser_list_path(
    *,
    project_id: str | None = None,
    status: str | None = None,
    metadata: MetadataFilter | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> str:
    """GET /api/browsers with its filters; ``metadata`` repeats, one per filter."""
    params: list[tuple[str, str]] = []
    if project_id is not None:
        params.append(("projectId", project_id))
    if status is not None:
        params.append(("status", status))
    params.extend(("metadata", m) for m in _metadata_values(metadata))
    if limit is not None:
        params.append(("limit", str(limit)))
    if cursor:
        params.append(("cursor", cursor))
    return "/api/browsers" + ("?" + urlencode(params) if params else "")


def _page(body: Any, key: str) -> tuple[list[dict], str | None]:
    """One page, from ``{key, nextCursor}``, an older ``{key}`` or a bare list."""
    if isinstance(body, list):
        return body, None
    body = body or {}
    cursor = body.get("nextCursor")
    return list(body.get(key) or []), (cursor if isinstance(cursor, str) and cursor else None)


def _follow(first: str | None, fetch: Callable[[str | None], tuple[list, str | None]]) -> Iterator:
    """Every item of every page; stops if a cursor repeats."""
    seen: set[str] = set()
    cursor = first
    while True:
        items, nxt = fetch(cursor)
        yield from items
        if not nxt or nxt in seen:
            return
        seen.add(nxt)
        cursor = nxt


def _proxy_change(*, rotate: bool = False, country: str | None = None, city: str | None = None, direct: bool = False, proxy: str | None = None) -> dict:
    asked = [k for k, v in (("rotate", rotate), ("country", country), ("direct", direct), ("proxy", proxy)) if v not in (None, False)]
    if len(asked) != 1:
        raise ValueError("set_proxy takes exactly one of rotate=True, country=... (with city=...), direct=True, proxy=...")
    if city is not None and country is None:
        raise ValueError("city needs its country too")
    if rotate:
        return {"rotate": True}
    if direct:
        return {"mode": "direct"}
    if country is not None:
        return {"country": country, **({"city": city} if city is not None else {})}
    return {"proxy": proxy}


@dataclass
class BrowserProxy:
    """How a browser goes out to the internet."""

    #: ``lizard`` (a residential proxy in ``country``), ``custom`` (your proxy) or ``direct``.
    mode: str
    country: str | None = None
    #: The proxy's display name (never its password), or None.
    proxy: str | None = None
    #: The city its residential proxy is in, or None.
    city: str | None = None
    #: The IP address the internet sees, checked while it runs; None when it could not be checked.
    exit_ip: str | None = None

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserProxy":
        return cls(mode=d.get("mode", ""), country=d.get("country"), city=d.get("city"), proxy=d.get("proxy"), exit_ip=d.get("exitIp"))


@dataclass
class BrowserDownload:
    """A file the browser downloaded."""

    name: str
    #: Bytes.
    size: int = 0
    modified_at: str | None = None

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserDownload":
        return cls(name=d["name"], size=int(d.get("size") or 0), modified_at=d.get("modifiedAt"))


@dataclass
class BrowserUpload:
    """A file put into the browser's ~/Uploads."""

    #: Where it is inside the browser's machine, for CDP's ``DOM.setFileInputFiles``. Playwright's
    #: ``set_input_files`` does not take it: that reads files of your own machine.
    path: str
    #: The name it got there (made safe: letters, digits, ``._-+()@`` and spaces).
    name: str
    size: int = 0

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserUpload":
        return cls(path=d["path"], name=d.get("name", ""), size=int(d.get("size") or 0))


@dataclass
class BrowserLimits:
    #: Browsers running (or starting) that you can reach.
    running: int
    #: The account's running-sandbox limit, which browsers count toward; None when it is in vCPU.
    running_limit: int | None = None
    #: ``sandboxes`` or ``vcpu``: what the account's limit counts.
    unit: str | None = None
    #: The account's vCPU limit for running sandboxes, when ``unit`` is ``vcpu``.
    vcpu_limit: int | None = None

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserLimits":
        return cls(running=int(d.get("running") or 0), running_limit=d.get("runningLimit"), unit=d.get("unit"), vcpu_limit=d.get("vcpuLimit"))


@dataclass
class Browser:
    """A browser. ``stop()`` stops it and saves its profile; as a context manager
    (``with lizard.browsers.create(...) as browser:``) it is stopped on exit.

    ``cdp_url``, ``live_url`` and ``desktop_url`` carry access tokens: treat them like passwords.
    They are left out of ``repr()``, so printing a browser does not show them.
    """

    #: ``brw_...``
    id: str
    #: ``starting``, ``running``, ``paused`` (its sandbox was paused), ``stopped`` or ``failed`` (see ``error``).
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
    #: Pages always render at the viewport size. None from an older server.
    fixed_viewport: bool | None = None
    #: Code may resize the browser window over CDP. None from an older server.
    allow_resizing: bool | None = None
    #: The Chrome DevTools Protocol WebSocket URL (``wss://...``), with an access token.
    #: Playwright: ``chromium.connect_over_cdp(cdp_url)``.
    cdp_url: str | None = field(default=None, repr=False)
    #: A page that shows the browser live, with an access token.
    live_url: str | None = field(default=None, repr=False)
    #: The whole desktop the browser runs on (VNC), while it runs, with an access token.
    desktop_url: str | None = field(default=None, repr=False)
    created_at: str | None = None
    stopped_at: str | None = None
    #: When the browser stops by itself, or None for no limit.
    expires_at: str | None = None
    #: USD per hour while it runs, proxy traffic not included.
    price_per_hour: float | None = None
    #: Labels given at create (``metadata``).
    metadata: dict = field(default_factory=dict)
    #: Seconds from start to stop (or now).
    duration_seconds: int | None = None
    #: USD so far at ``price_per_hour`` (proxy traffic not included).
    browser_cost: float | None = None
    #: The city its residential proxy is in, or None.
    city: str | None = None
    #: Bytes sent and received through the residential proxy, read once a minute and at the stop.
    #: None from an older server.
    proxy_bytes: int | None = None
    #: USD so far for ``proxy_bytes``.
    proxy_cost: float | None = None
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
            fixed_viewport=d.get("fixedViewport"),
            allow_resizing=d.get("allowResizing"),
            cdp_url=d.get("cdpUrl"),
            live_url=d.get("liveUrl"),
            desktop_url=d.get("desktopUrl"),
            created_at=d.get("createdAt"),
            stopped_at=d.get("stoppedAt"),
            expires_at=d.get("expiresAt"),
            price_per_hour=d.get("pricePerHour"),
            metadata=dict(d.get("metadata") or {}),
            duration_seconds=d.get("durationSeconds"),
            browser_cost=d.get("browserCost"),
            city=d.get("city"),
            proxy_bytes=d.get("proxyBytes"),
            proxy_cost=d.get("proxyCost"),
            error=d.get("error"),
        )
        browser._api = api  # type: ignore[misc]
        return browser

    def _need_api(self) -> "BrowsersAPI":
        if self._api is None:
            raise RuntimeError("This Browser was not returned by a client; use lizard.browsers with its id")
        return self._api

    def get_proxy(self) -> BrowserProxy:
        """How it goes out now: mode, proxy, country and the exit IP (checked live, can take a few seconds)."""
        return self._need_api().get_proxy(self.id)

    def set_proxy(
        self, *, rotate: bool = False, country: str | None = None, city: str | None = None, direct: bool = False, proxy: str | None = None,
    ) -> "Browser":
        """Change the proxy while it runs: exactly one of ``rotate=True``, ``country="de"`` (with
        ``city="Berlin"`` for one city), ``direct=True``, ``proxy="http://user:pass@host:port"``. Updates this object and returns it."""
        fresh = self._need_api().set_proxy(self.id, rotate=rotate, country=country, city=city, direct=direct, proxy=proxy)
        for f in self.__dataclass_fields__:
            setattr(self, f, getattr(fresh, f))
        return self

    def rotate_proxy(self) -> "Browser":
        """A new residential IP in the same country, and city if it has one. Updates this object."""
        return self.set_proxy(rotate=True)

    def downloads(self) -> list[BrowserDownload]:
        """Files it downloaded (finished ones), newest first."""
        return self._need_api().downloads(self.id)

    def download(self, name: str) -> bytes:
        """A downloaded file's bytes, by its name in ``downloads()``."""
        return self._need_api().download(self.id, name)

    def upload(self, name: str, data: bytes | str) -> BrowserUpload:
        """Put a file (up to 25 MB) into the browser's ~/Uploads; returns its ``path`` there."""
        return self._need_api().upload(self.id, name, data)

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
    #: Whether ``city`` can be used right now.
    cities_available: bool = False

    @classmethod
    def _from_dict(cls, d: dict) -> "BrowserCountries":
        return cls(
            countries=[BrowserCountry(code=c["code"], name=c.get("name", c["code"])) for c in d.get("countries") or []],
            proxy_price_per_gb=d.get("proxyPricePerGb"),
            proxies_available=bool(d.get("proxiesAvailable")),
            cities_available=bool(d.get("citiesAvailable")),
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
    #: Where its browsers go out from when ``create()`` names no place, or None.
    country: str | None = None
    city: str | None = None
    #: Where the newest browser that used it went out from: ``{"mode": "country" | "custom" |
    #: "direct", "country": ..., "city": ...}``, or None for one no browser has used.
    last_location: dict | None = None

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
            country=d.get("country"),
            city=d.get("city"),
            last_location=d.get("lastLocation"),
        )


def _no_project() -> str | None:
    return None


# `query` is also a keyword argument of profiles.list(); keep the helper reachable under another name.
_query = query


class BrowserProfilesAPI:
    """Browser profiles: cookies, logins and local storage kept between browsers.
    Reached as ``lizard.browsers.profiles``."""

    def __init__(self, client: "PlatformClient", default_project_id: Callable[[], str | None] = _no_project) -> None:
        self._client = client
        self._default_project_id = default_project_id

    def list(
        self, *, project_id: str | None = None, query: str | None = None, limit: int | None = None, cursor: str | None = None,
    ) -> list[BrowserProfile]:
        """One page of profiles, newest first (``query`` matches the name). ``iterate()`` follows every page."""
        return self.list_page(project_id=project_id, query=query, limit=limit, cursor=cursor)[0]

    def list_page(
        self, *, project_id: str | None = None, query: str | None = None, limit: int | None = None, cursor: str | None = None,
    ) -> tuple[list[BrowserProfile], str | None]:
        """One page of profiles and the cursor of the next (None on the last page)."""
        body = self._client.get(_query("/api/browser-profiles", projectId=project_id, query=query, limit=limit, cursor=cursor or None))
        items, nxt = _page(body, "profiles")
        return [BrowserProfile._from_dict(p) for p in items], nxt

    def iterate(
        self, *, project_id: str | None = None, query: str | None = None, limit: int | None = None, cursor: str | None = None,
    ) -> Iterator[BrowserProfile]:
        """Every profile, page after page: ``for p in lizard.browsers.profiles.iterate(query="shop"):``."""
        return _follow(cursor, lambda c: self.list_page(project_id=project_id, query=query, limit=limit, cursor=c))

    def create(
        self, *, name: str | None = None, project_id: str | None = None, country: str | None = None, city: str | None = None,
    ) -> BrowserProfile:
        """Create a profile. No name: a random one such as ``calm-otter``. ``country`` and ``city``:
        where its browsers go out from when ``browsers.create()`` names no place."""
        project_id = project_id if project_id is not None else self._default_project_id()
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if project_id is not None:
            body["projectId"] = project_id
        if country is not None:
            body["country"] = country
        if city is not None:
            body["city"] = city
        return BrowserProfile._from_dict(self._client.post("/api/browser-profiles", body))

    def get(self, ref: str, *, project_id: str | None = None) -> BrowserProfile:
        """A profile by id (``bprof_...``) or name. A name is looked up in ``project_id``, else the
        client's ``project``, else the account's default project; the same goes for the methods below."""
        return BrowserProfile._from_dict(self._client.get(self._path(ref, project_id)))

    def rename(self, ref: str, name: str, *, project_id: str | None = None) -> BrowserProfile:
        """Rename a profile (by id or name)."""
        return self.update(ref, name=name, project_id=project_id)

    def update(
        self, ref: str, *, name: str | None = None, country: str | None = _UNSET, city: str | None = None, project_id: str | None = None,
    ) -> BrowserProfile:
        """Change a profile's name, or where its browsers go out from when ``browsers.create()`` names no
        place: ``country`` (``None`` = no place), with ``city`` for one city of it. What is left out stays;
        a new country without a city clears the city."""
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if country is not _UNSET:
            body["country"] = country
        if city is not None:
            body["city"] = city
        return BrowserProfile._from_dict(self._client.patch(self._path(ref, project_id), body))

    def delete(self, ref: str, *, project_id: str | None = None) -> None:
        """Delete a profile (by id or name) and everything saved in it."""
        self._client.delete(self._path(ref, project_id))

    def _path(self, ref: str, project_id: str | None) -> str:
        """Names are per project: a name is looked up in the project ``create()`` would put it in."""
        if ref.startswith("bprof_"):
            return f"/api/browser-profiles/{segment(ref)}"
        project_id = project_id if project_id is not None else self._default_project_id()
        if "/" not in ref and "\\" not in ref:
            return _query(f"/api/browser-profiles/{segment(ref)}", projectId=project_id)
        # The API's address cannot carry a slash inside a name: find its id.
        for p in self.iterate(project_id=project_id, query=ref):
            if p.name.lower() == ref.lower():
                return f"/api/browser-profiles/{segment(p.id)}"
        err = NotFoundError("Profile not found")
        err.status_code, err.code = 404, "PROFILE_NOT_FOUND"
        raise err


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
        country: str | None = _UNSET,
        city: str | None = None,
        proxy: str | None = None,
        profile: str | None = None,
        size: BrowserSize | None = None,
        timeout_minutes: int | None = None,
        solve_captchas: bool | None = None,
        viewport: dict | None = None,
        fixed_viewport: bool | None = None,
        allow_resizing: bool | None = None,
        environment: str | None = None,
        agents: Sequence[str] | None = None,
        metadata: Mapping[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> Browser:
        """Start a browser. Returns once Chrome is running (usually 2-15 s).

        :param project_id: The project it belongs to. Defaults to the client's ``project``.
        :param country: Two-letter country code: browse through a residential proxy there.
            ``None`` = no proxy, also when the profile has a country. Left out, the profile's
            country is used, if it has one.
        :param city: Not available yet: the server answers ``CITIES_NOT_AVAILABLE``. Pass only ``country``.
        :param proxy: Your own proxy, e.g. ``http://user:pass@host:port``. Stored encrypted;
            shown without its password.
        :param profile: A profile id (``bprof_...``) or name, or ``"new"`` for a new profile
            with a random name. One running browser per profile.
        :param size: ``"small"``, ``"medium"`` (default), ``"large"`` or ``"big"``.
        :param timeout_minutes: Stop after this many minutes (default 60, at most 10080; ``0`` = no limit).
        :param solve_captchas: Solve reCAPTCHA v2 and Cloudflare Turnstile automatically (default True).
        :param viewport: ``{"width": 1280, "height": 800}``; 640-3840 by 480-2160 (default 1920 by 1080).
        :param fixed_viewport: Pages always render at the viewport size, whatever size your code
            asks for (default True).
        :param allow_resizing: Your code may resize the browser window over CDP (default False).
            Sites can notice a resized window.
        :param environment: Start with one of the project's environments, by name or id: its
            variables, agent instructions and GitHub repositories. ``"default"``, or
            left out, is the project's own; ``"none"`` is nothing. Anyone with the browser's ``cdp_url``, ``live_url``
            or ``desktop_url`` can read them.
        :param agents: The coding agents signed in with the project's logins, such as
            ``["claude", "codex"]``. Left out, every connected one; ``[]``, none.
        :param metadata: Labels to find it by later (``list(metadata=...)``): up to 10 keys
            (key <= 64, value <= 256 characters).
        :param idempotency_key: Retry-safe launch: the same key (1-128 characters) within 24 h
            returns the browser the first request made, never a second one, also when that browser
            has stopped since: check ``status`` (``Idempotency-Key``).

        Errors carry the server's ``code``: ``PROFILE_IN_USE`` (409), ``PROFILE_NOT_FOUND``
        (404), ``PROFILE_NAME_TAKEN`` (409), ``BROWSER_START_FAILED`` (502),
        ``PROXY_NOT_CONFIGURED`` (503), ``PROXY_NOT_WORKING`` (400: nothing answers through
        your proxy), ``COUNTRY_NOT_AVAILABLE`` (503), ``CITY_NOT_FOUND`` (400), ``CITY_BUSY`` and
        ``CITIES_NOT_AVAILABLE`` (503), ``INVALID_IDEMPOTENCY_KEY`` (400),
        ``IDEMPOTENCY_IN_PROGRESS`` (409: the first launch with this key is still starting).
        """
        project_id = project_id if project_id is not None else self._default_project_id()
        body: dict[str, Any] = {}
        for key, value in (
            ("projectId", project_id), ("city", city), ("proxy", proxy), ("profile", profile),
            ("size", size), ("timeoutMinutes", timeout_minutes), ("solveCaptchas", solve_captchas),
            ("viewport", viewport), ("fixedViewport", fixed_viewport), ("allowResizing", allow_resizing),
            ("environment", environment), ("agents", list(agents) if agents is not None else None),
            ("metadata", dict(metadata) if metadata is not None else None),
        ):
            if value is not None:
                body[key] = value
        if country is not _UNSET:
            body["country"] = country
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key is not None else None
        return Browser._from_dict(self._client.post("/api/browsers", body, timeout=_CREATE_TIMEOUT_S, headers=headers), self)

    def list(
        self,
        *,
        project_id: str | None = None,
        status: BrowserListStatus | None = None,
        metadata: MetadataFilter | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> list[Browser]:
        """One page of browsers, running first, then newest. ``iterate()`` follows every page.

        :param status: ``"running"`` (starting or running), ``"stopped"`` or ``"all"`` (default).
        :param metadata: Label filters, all must match: ``{"job": "crawl-42"}``, ``{"job": None}``
            (has the key) or ``["job", "team=growth"]``.
        :param limit: Page size, 1-100 (default 50).
        :param cursor: The ``next_cursor`` of the previous page (``list_page``).
        """
        return self.list_page(project_id=project_id, status=status, metadata=metadata, limit=limit, cursor=cursor)[0]

    def list_page(
        self,
        *,
        project_id: str | None = None,
        status: BrowserListStatus | None = None,
        metadata: MetadataFilter | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> tuple[list[Browser], str | None]:
        """One page of browsers and the cursor of the next (None on the last page)."""
        body = self._client.get(_browser_list_path(project_id=project_id, status=status, metadata=metadata, limit=limit, cursor=cursor))
        items, nxt = _page(body, "browsers")
        return [Browser._from_dict(b, self) for b in items], nxt

    def iterate(
        self,
        *,
        project_id: str | None = None,
        status: BrowserListStatus | None = None,
        metadata: MetadataFilter | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> Iterator[Browser]:
        """Every browser, page after page: ``for b in lizard.browsers.iterate(status="running"):``."""
        return _follow(cursor, lambda c: self.list_page(project_id=project_id, status=status, metadata=metadata, limit=limit, cursor=c))

    def limits(self, *, project_id: str | None = None) -> BrowserLimits:
        """How many browsers run, and the account limit they count toward (browsers are sandboxes)."""
        return BrowserLimits._from_dict(self._client.get(query("/api/browsers/limits", projectId=project_id)))

    def get_proxy(self, browser_id: str) -> BrowserProxy:
        """How a browser goes out now: mode, proxy, country and the exit IP (checked live)."""
        return BrowserProxy._from_dict(self._client.get(f"/api/browsers/{segment(browser_id)}/proxy"))

    def set_proxy(
        self, browser_id: str, *, rotate: bool = False, country: str | None = None, city: str | None = None,
        direct: bool = False, proxy: str | None = None,
    ) -> Browser:
        """Change a running browser's proxy: exactly one of ``rotate=True`` (a new residential IP,
        same place), ``country="de"`` (with ``city="Berlin"`` for one city), ``direct=True`` (no proxy), ``proxy="http://user:pass@host:port"``.
        Returns the browser as it is now. Open connections keep their route.

        Errors: ``BROWSER_NOT_RUNNING`` (409), ``NO_LIZARD_PROXY`` (409, rotate without a country),
        ``PROXY_NOT_CONFIGURED`` (503).
        """
        body = _proxy_change(rotate=rotate, country=country, city=city, direct=direct, proxy=proxy)
        return Browser._from_dict(self._client.patch(f"/api/browsers/{segment(browser_id)}/proxy", body), self)

    def rotate_proxy(self, browser_id: str) -> Browser:
        """A new residential IP in the same country, and city if it has one."""
        return self.set_proxy(browser_id, rotate=True)

    def downloads(self, browser_id: str) -> list[BrowserDownload]:
        """Files a running browser downloaded (finished ones), newest first."""
        body = self._client.get(f"/api/browsers/{segment(browser_id)}/downloads") or {}
        return [BrowserDownload._from_dict(f) for f in body.get("files") or []]

    def download(self, browser_id: str, name: str) -> bytes:
        """A downloaded file's bytes. ``DOWNLOAD_NOT_FOUND`` (404) when there is none by that name."""
        return self._client.get_bytes(f"/api/browsers/{segment(browser_id)}/downloads/{segment(name)}")

    def upload(self, browser_id: str, name: str, data: bytes | str) -> BrowserUpload:
        """Put a file (up to 25 MB) into a running browser's ~/Uploads. Returns its ``path`` there,
        for CDP's ``DOM.setFileInputFiles``. A str is sent as UTF-8. Playwright needs no upload:
        ``page.set_input_files("input[type=file]", "local.pdf")`` sends a file of your machine."""
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        if len(raw) > UPLOAD_MAX_BYTES:
            raise ValueError(f"upload is {len(raw)} bytes; at most {UPLOAD_MAX_BYTES}")
        body = {"name": name, "content": base64.b64encode(raw).decode("ascii")}
        return BrowserUpload._from_dict(self._client.post(f"/api/browsers/{segment(browser_id)}/files", body))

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

    def cities(self, country: str) -> list[str]:
        """The cities of a country (``de``) a residential proxy can be in, by name."""
        return (self._client.get(query("/api/browsers/cities", country=country)) or {}).get("cities") or []
