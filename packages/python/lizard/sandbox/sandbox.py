from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
import time

from ..config import ConnectionConfig, HTTP_TIMEOUT_S, DEFAULT_SANDBOX_REGION, DEFAULT_SANDBOX_TIMEOUT_MS
from .process import Process
from .fs import Fs
from .desktop import Desktop
from ..config import path_segment as _q


class SandboxSnapshot(TypedDict):
    id: str
    name: str
    projectId: str
    workspaceId: str
    region: str
    sourceSandboxId: str
    status: Literal["building", "warming", "ready", "paused", "suspended", "failed"]
    poolSize: int
    readyCount: int
    error: str | None
    cpus: int
    memoryMb: int
    #: Unix milliseconds.
    createdAt: int
    #: Deprecated: always ``"project"``, since every snapshot restores only in its own project.
    #: Kept because the server still returns it.
    scope: "SnapshotScope"
    #: The user who took it; ``None`` for snapshots from before snapshots belonged to a user.
    createdBy: str | None
    #: Whether the source had a volume attached (a restore then cannot attach another);
    #: ``None`` for older snapshots, which cannot take one.
    sourceVolume: bool | None
    #: Account-wide: restorable in any project of any workspace with the same owner (same
    #: region). ``False``: restores only in its own project. See
    #: :meth:`Sandbox.set_snapshot_account_wide`.
    accountWide: bool


#: Deprecated: every snapshot restores only in its own project and region, so a snapshot's
#: scope is always ``"project"``. ``"user"`` and ``"workspace"`` remain only so old code keeps
#: working.
SnapshotScope = Literal["user", "workspace", "project"]


@dataclass
class ExposedPort:
    """A sandbox port published on a public HTTPS hostname. See :meth:`Sandbox.expose_port`."""

    #: Hostname without a scheme, e.g. ``abc-3000.sandbox.eu-west-lim-a.onlizard.com``.
    hostname: str
    #: A browser URL that carries the access token (``?lizard_token=...``).
    url: str
    port: int
    #: The port is private: every request needs this token, either as the
    #: ``X-Lizard-Access-Token`` header or once as ``?lizard_token=`` (a browser
    #: then gets a cookie).
    access_token: str


@dataclass
class SandboxInfo:
    sandbox_id: str
    template: str
    started_at: str
    end_at: str
    #: Region the sandbox runs in -- the volume's region when one is attached.
    region: str | None = None
    status: str | None = None
    pause_error: str | None = None
    #: The sandbox runtime: ``"firecracker"`` (a microVM), or None when unknown.
    runtime: str | None = None
    size: str | None = None
    price_per_hour: float | None = None
    #: False when the sandbox was created with ``internet_access=False``; None from older servers.
    internet_access: bool | None = None
    #: With no internet: what is still reachable (``allowed_hosts`` at create).
    allowed_hosts: list[str] | None = None
    #: What the end of the lifetime does: ``"delete"`` or ``"pause"``; None from older servers.
    on_timeout: str | None = None
    #: Paused (files only) once idle this long, in ms; None: never.
    idle_timeout_ms: int | None = None
    cpus: int | None = None
    memory_mb: int | None = None
    metadata: dict[str, str] | None = None


def _to_sandbox_info(s: dict) -> SandboxInfo:
    """Build a SandboxInfo from either sandbox response shape.

    Every field but the id is read with .get(): a sandbox read back immediately
    after its create is answered from the in-flight record, which carries fewer
    fields than the stored row, and requiring startedAt there made get_info()
    raise KeyError on a sandbox that was running perfectly well.
    """
    return SandboxInfo(
        sandbox_id=s.get("sandboxId") or s["id"],
        template=s.get("template", ""),
        started_at=s.get("startedAt", ""),
        end_at=s.get("endAt") or s.get("expiresAt") or "",
        region=s.get("region"),
        status=s.get("status"),
        pause_error=s.get("pauseError"),
        runtime=s.get("runtime"),
        size=s.get("size"),
        price_per_hour=s.get("pricePerHour"),
        internet_access=s.get("internetAccess"),
        allowed_hosts=s.get("allowedHosts"),
        on_timeout=s.get("onTimeout"),
        idle_timeout_ms=s.get("idleTimeoutMs"),
        cpus=s.get("cpus"),
        memory_mb=s.get("memoryMb"),
        metadata=s.get("metadata"),
    )


def _region_unavailable(res: Any) -> bool:
    """The platform's answer for a region that takes no new sandboxes for now."""
    try:
        body = res.json()
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("code") == "region_unavailable"


@dataclass
class ForkResult:
    """One entry of :meth:`Sandbox.fork`'s result: the new sandbox, or why that
    copy could not be made (e.g. the account's sandbox limit)."""

    sandbox: "Sandbox | None" = None
    info: SandboxInfo | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.sandbox is not None


class Sandbox:
    """
    A Linux sandbox in a Firecracker microVM.

    Run commands, read and write files, and expose HTTP ports in a sandbox. A
    sandbox boots in well under a second; :meth:`pause` and :meth:`resume` keep its
    files (processes restart), :meth:`snapshot` saves it in about 2 s and
    :meth:`restore` starts a copy in about 0.4 s, and :meth:`fork` copies a running
    sandbox's files into new sandboxes that boot fresh (no memory or running processes).

    Sandboxes are **ephemeral**: killing one, or letting it hit its timeout,
    discards everything written inside it. State that has to outlive a sandbox
    belongs on a :class:`~lizard.Volume`, a separate disk mounted at ``/workspace``
    that a later sandbox can re-attach.

    Example::

        from lizard import Sandbox

        with Sandbox.create("base", project="my-project") as sandbox:
            sandbox.fs.write("/tmp/hello.txt", "hello world")
            result = sandbox.process.exec_("cat /tmp/hello.txt")
            if result.exit_code != 0:
                raise RuntimeError(result.stderr)
            print(result.stdout)

    Can also be used as a context manager::

        with Sandbox.create("interpreter", project="my-project") as sandbox:
            sandbox.fs.write("/app/main.py", "print('done')")
            sandbox.process.exec_("python /app/main.py")
    """

    _default_template = "base"
    _default_timeout_ms = DEFAULT_SANDBOX_TIMEOUT_MS

    def __init__(
        self,
        sandbox_id: str,
        *,
        api_key: str | None = None,
        api_url: str | None = None,
        timeout_ms: int | None = None,
    ):
        self.sandbox_id = sandbox_id
        self._config = ConnectionConfig(api_key=api_key, api_url=api_url, timeout_ms=timeout_ms)
        #: The token that opens this sandbox's published ports. Set by
        #: :meth:`get_host` and :meth:`expose_port`; send it as the
        #: ``X-Lizard-Access-Token`` header.
        self.access_token: str | None = None
        self._pc = None
        self.fs = Fs(self.sandbox_id, self._config)
        self.process = Process(self.sandbox_id, self._config)
        #: Drive the graphical desktop of a ``desktop``-template sandbox: stream it to
        #: a browser, take screenshots, click and type. See :class:`Desktop`.
        self.desktop = Desktop(self.sandbox_id, self._config, self.process, self.fs)

    @classmethod
    def create(
        cls,
        template: str | None = None,
        *,
        snapshot_id: str | None = None,
        size: Literal["nano", "mini", "small", "medium", "large", "big"] | None = None,
        project: str | None = None,
        project_id: str | None = None,
        api_key: str | None = None,
        api_url: str | None = None,
        timeout_ms: int | None = None,
        metadata: dict[str, str] | None = None,
        envs: dict[str, str] | None = None,
        region: str | None = None,
        volume_id: str | None = None,
        volume_name: str | None = None,
        lizard_token: str | None = None,
        environment: str | None = None,
        internet_access: bool = True,
        allowed_hosts: list[str] | None = None,
        on_timeout: Literal["delete", "pause"] | None = None,
        idle_timeout_ms: int | None = None,
    ) -> "Sandbox":
        """
        Boot a new Lizard sandbox from the specified template.

        Template availability and installed tools depend on the platform and region.
        Use ``base`` for shell commands, ``interpreter`` for Python with the data
        stack (use :class:`~lizard.CodeSandbox` to run code snippets in it), or
        ``desktop`` for a graphical desktop.

        Every sandbox must belong to a project — billing is metered per project.
        Pass ``project`` (its ID, slug, or name) or an exact ``project_id``, or
        create sandboxes through a :class:`~lizard.Lizard` client, which pins the
        project for you.

        :param template: Template name. Defaults to ``base``.
        :param snapshot_id: Create from a private saved snapshot. The project must be
            the snapshot's own, or, for an account-wide snapshot, any project of a
            workspace with the same owner. The sandbox runs at the snapshot's size unless
            ``size`` names another: a snapshot taken since 2026-11-11 starts at any size (billed
            flat at that size); an older one keeps its own size.
        :param size: Machine size, billed flat per hour (per second of running
            time): ``"nano"`` (0.5 vCPU / 1 GB, $0.00405/h; one vCPU held to
            half a core; ``base``, ``claude`` and ``codex`` templates only),
            ``"mini"`` (1 vCPU / 2 GB, $0.0081/h; ``base``, ``claude``,
            ``codex`` and ``interpreter`` templates only), ``"small"`` (2 vCPU /
            4 GB, $0.0162/h), ``"medium"`` (4 vCPU / 8 GB, $0.0324/h, the
            default), ``"large"`` (8 vCPU / 16 GB, $0.0648/h) or ``"big"``
            (16 vCPU / 32 GB, $0.1296/h; paid plans only; ``base``, ``claude``,
            ``codex``, ``interpreter`` and ``desktop`` templates only). Nano,
            Mini and Big take no volume. CPU/RAM are included; idle running
            time is billed.
            The Pro trial runs up to 4 vCPU of sandboxes at a time (1 Medium,
            2 Small, 4 Mini or 8 Nano, or a mix), in US regions only (no size =
            ``"small"`` there); Large and Big unlock after the first payment.
            Until then ``"large"`` and ``"big"`` raise ``AuthenticationError``
            (HTTP 403, ``code`` ``SANDBOX_SIZE_NOT_ALLOWED``), another region
            the same with ``TRIAL_SANDBOX_REGION``, and a sandbox that would go
            over 4 vCPU with ``TRIAL_SIZE_RUNNING`` (pause or delete one first).
            Trial sandboxes are deleted 1 hour after they start at the latest
            (see ``timeout_ms``).
            Sandbox egress includes 2 TB per account over a rolling 30 days:
            https://lizard.build/docs/platform/limits/#sandbox-egress
            A successful pause stops compute charges. A paused sandbox costs
            $0.14 per GB-month of used disk space until you resume or delete it,
            and so does each snapshot until you delete it. Persistent Volumes
            bill separately.
        :param timeout_ms: Sandbox lifetime in milliseconds (default 300,000 =
            5 minutes; ``0`` = no deadline). On the Pro trial a sandbox lives
            1 hour at most, then it is deleted: ``0`` gets 1 hour, and more than
            3,600,000 raises ``AuthenticationError`` (HTTP 403, ``code``
            ``TRIAL_SANDBOX_LIFETIME``). Longer lifetimes unlock after the first
            payment.
        :param on_timeout: What the end of the lifetime does. ``"delete"``
            (default): the sandbox is deleted with its files. ``"pause"``: it is
            paused instead, files only, like :meth:`pause` (compute billing stops,
            files and id stay); a resume runs with no lifetime until
            :meth:`set_timeout` sets one. A safety net for a long-lived sandbox:
            keep moving the lifetime forward while it is in use. Firecracker
            sandboxes only (HTTP 400 ``ON_TIMEOUT_PAUSE_UNSUPPORTED``); not on the
            Pro trial (HTTP 403 ``TRIAL_ON_TIMEOUT_PAUSE``).
        :param idle_timeout_ms: Pause the sandbox, files only like :meth:`pause`,
            once it has been idle this long: 60000 (1 minute) to 604800000
            (7 days). Off by default. Idle means, the whole time: almost no CPU,
            almost nothing sent and no calls on the sandbox through the API
            (commands, files, processes...; reading its info does not count). A
            resume starts the clock again. Running programs stop at the pause.
            Change it later with :meth:`set_idle_timeout`. Firecracker sandboxes
            only (HTTP 400 ``IDLE_PAUSE_UNSUPPORTED``); not every account has it
            yet (HTTP 403 ``IDLE_PAUSE_UNAVAILABLE``).
        :param project: Project ID, slug, or name the sandbox belongs to.
        :param metadata: Your own key/value labels for the sandbox, returned by
            :meth:`get_info` and :meth:`list`.
        :param envs: Environment variables set in the sandbox, visible to every
            command it runs.
        :param project_id: Exact project ID — skips resolving ``project``.
        :param region: Region to run the sandbox in, e.g. ``"us-east-1"``. Leave
            unset when attaching a volume: a volume is node-local, so the server
            places the sandbox in the volume's own region. Naming a region the
            volume is not in is rejected with a 400 rather than silently moved —
            that combination cannot be satisfied. Defaults to ``"us-east-1"``, or
            to the volume's or snapshot's region when one is given.
        :param volume_name: Attach a persistent volume by name, mounted at
            ``/workspace``. A volume's name is its key inside a project, so this is
            usually what you want. Requires an exact ``project_id``.
        :param volume_id: Attach a persistent volume by id, mounted at ``/workspace``
            inside the sandbox. See :class:`lizard.Volume`.
        :param environment: Start with the variables of one of the project's named
            sandbox environments (dashboard: Sandboxes → Environment; CLI:
            ``lizard sandbox environments``) instead of its default ones. The
            environment's name. ``envs`` given here still win over it; an unknown
            name is refused.
        :param lizard_token: A ``liz_`` API key to write into the sandbox so the
            ``lizard`` CLI works inside it. The CLI is preinstalled in every
            template; this is what authenticates it. The key must belong to the
            caller — the server verifies that and skips the injection otherwise.

            **Security:** anything running in the sandbox can read this key, and
            sandboxes run untrusted code. Pass a **workspace-scoped** key rather
            than a full-access one. Scopes are enforced end to end, so a scoped
            key that escapes is bounded to that one workspace.
        :param internet_access: ``False``: no internet for the sandbox's whole
            life, its resumes and forks included (no outbound TCP, UDP, DNS or
            ping) and no public ports (``expose_port`` is refused); commands
            and files still work. Set at create
            only. Not available with a container volume or snapshot.
        :param allowed_hosts: With no internet, these stay reachable: a host
            name (``"pypi.org"``, or ``"*.pythonhosted.org"`` for its subdomains)
            on ports 80 and 443, or an IPv4 address or range on every port.
            Implies ``internet_access=False``. Up to 50. With a host name in the
            list DNS (8.8.8.8) is open too so names resolve; a list of addresses
            only keeps DNS closed.

        Example::

            sandbox = Sandbox.create("base", project="my-project")
        """
        import httpx

        from ..project import require_project_ref, resolve_project_id

        # A sandbox must belong to a project — billing is metered per project.
        # The API rejects project-less creates with 400 PROJECT_REQUIRED;
        # checking here first reports the missing project before the missing key.
        exact_id, project_ref = require_project_ref(project=project, project_id=project_id)
        config = ConnectionConfig(api_key=api_key, api_url=api_url, timeout_ms=timeout_ms)
        effective_template = template or cls._default_template
        effective_timeout = timeout_ms if timeout_ms is not None else cls._default_timeout_ms
        resolved_project_id = exact_id or resolve_project_id(project_ref, config)

        body: dict[str, Any] = {
            "template": effective_template,
            "timeoutMs": effective_timeout,
            "projectId": resolved_project_id,
        }
        if snapshot_id is not None:
            body["snapshotId"] = snapshot_id
        if size is not None:
            body["size"] = size
        if metadata:
            body["metadata"] = metadata
        if envs:
            body["envs"] = envs
        # No region: us-east-1. A volume or a snapshot exists in one region only, so with
        # either the server places the sandbox there instead.
        default_region = not region and not volume_id and not volume_name and snapshot_id is None
        if region or default_region:
            body["region"] = region or DEFAULT_SANDBOX_REGION
        if volume_id:
            body["volumeId"] = volume_id
        if volume_name:
            body["volumeName"] = volume_name
        if lizard_token:
            body["lizardToken"] = lizard_token
        if environment:
            body["environment"] = environment
        # Sent only when asked: every other create stays what it was.
        if internet_access is False or allowed_hosts:
            body["internetAccess"] = False
        if allowed_hosts:
            body["allowedHosts"] = list(allowed_hosts)
        if on_timeout:
            body["onTimeout"] = on_timeout
        if idle_timeout_ms:
            body["idleTimeoutMs"] = idle_timeout_ms

        res = httpx.post(
            f"{config.api_url}/api/sandboxes",
            headers=config.headers,
            json=body,
            timeout=HTTP_TIMEOUT_S,
        )
        # New sandboxes paused in the default region: ask again without one, and the
        # platform picks an open region. A region the caller named is never swapped.
        if default_region and res.status_code == 503 and _region_unavailable(res):
            res = httpx.post(
                f"{config.api_url}/api/sandboxes",
                headers=config.headers,
                json={k: v for k, v in body.items() if k != "region"},
                timeout=HTTP_TIMEOUT_S,
            )

        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

        data = res.json()
        # A server that predates the option ignores it and starts a sandbox WITH internet:
        # asked for none, anything but an explicit false is deleted, never handed over.
        # An older server ignores allowed_hosts: that sandbox would have no internet at all.
        unsupported = bool(allowed_hosts) and not isinstance(data.get("allowedHosts"), list)
        if unsupported or ((internet_access is False or allowed_hosts) and data.get("internetAccess") is not False):
            try:
                httpx.delete(f"{config.api_url}/api/sandboxes/{_q(data['sandboxId'])}",
                             headers=config.headers, timeout=HTTP_TIMEOUT_S)
            except Exception:
                pass
            from ..errors import LizardError
            raise LizardError("This server does not support allowed_hosts yet; the sandbox it started was deleted"
                              if unsupported else
                              "This server does not support internet_access=False yet; "
                              "the sandbox it started had internet and was deleted")
        return cls(
            data["sandboxId"],
            api_key=api_key,
            api_url=api_url,
            timeout_ms=timeout_ms,
        )

    @classmethod
    def connect(
        cls,
        sandbox_id: str,
        *,
        api_key: str | None = None,
        api_url: str | None = None,
    ) -> "Sandbox":
        """
        Connect to an existing sandbox by its ID.

        Verifies the sandbox exists and is reachable, then returns a handle to it.
        Raises :class:`~lizard.NotFoundError` if it has been killed or expired.

        Connecting reads sandbox metadata without changing its state.

        Example::

            sandbox = Sandbox.connect("sandbox_abc123")
        """
        import httpx

        config = ConnectionConfig(api_key=api_key, api_url=api_url)
        res = httpx.get(
            f"{config.api_url}/api/sandboxes/{_q(sandbox_id)}",
            headers=config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

        return cls(sandbox_id, api_key=api_key, api_url=api_url)

    @classmethod
    def list(cls, *, project_id: str | None = None, api_key: str | None = None, api_url: str | None = None) -> list[SandboxInfo]:
        """List all running sandboxes for the authenticated account."""
        import httpx

        config = ConnectionConfig(api_key=api_key, api_url=api_url)
        res = httpx.get(f"{config.api_url}/api/projects/{_q(project_id)}/sandboxes" if project_id else f"{config.api_url}/api/sandboxes", headers=config.headers, timeout=HTTP_TIMEOUT_S)
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

        return [
            _to_sandbox_info(s)
            for s in res.json()
        ]

    def kill(self) -> bool:
        """
        Kill the sandbox and release its resources immediately.

        :returns: ``True`` if the sandbox was terminated, ``False`` if it was already gone.
        """
        import httpx

        res = httpx.delete(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}",
            headers=self._config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if res.status_code == 404:
            return False
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)
        return True

    def pause(self, fast: bool = False, full: bool = False, memory: bool | None = None) -> bool:
        """Pause the sandbox: compute stops and its files are kept. Wait with
        ``wait_for_status("paused")`` before resuming. The pause keeps files only:
        about a second whatever the RAM, running processes end and the resume boots
        the sandbox fresh. ``fast``, ``full`` and ``memory`` are deprecated and
        ignored (memory pauses are off)."""
        # Memory pauses are off: no choice is sent, so the platform's default (files only) applies.
        import httpx

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}/pause",
            headers=self._config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if res.status_code == 404:
            return False
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)
        return True

    def resume(self) -> bool:
        """Resume a paused sandbox: booted fresh with its saved files.
        Wait with ``wait_for_status("running")`` before running commands."""
        import httpx

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}/resume",
            headers=self._config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if res.status_code == 404:
            return False
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)
        return True

    def set_timeout(self, timeout_ms: int, *, on_timeout: Literal["delete", "pause"] | None = None) -> None:
        """Extend or reduce the sandbox timeout (milliseconds from now).

        ``on_timeout``: what the end of the lifetime does from now on, ``"delete"`` or
        ``"pause"`` (see ``on_timeout`` on :meth:`create`); left out, the sandbox keeps what it has.

        On the Pro trial a sandbox cannot live past 1 hour from its creation: a
        later deadline raises ``AuthenticationError`` (HTTP 403, ``code``
        ``TRIAL_SANDBOX_LIFETIME``, with ``latestExpiresAt``).
        """
        import httpx

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}/timeout",
            headers=self._config.headers,
            json={"timeoutMs": timeout_ms, **({"onTimeout": on_timeout} if on_timeout else {})},
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

    def set_idle_timeout(self, idle_timeout_ms: int | None) -> None:
        """Pause this sandbox automatically, files only, once it has been idle this long
        (60000 to 604800000 ms; see ``idle_timeout_ms`` on :meth:`create`). ``None`` (or 0):
        never pause it for being idle.
        """
        import httpx

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}/idle-timeout",
            headers=self._config.headers,
            json={"idleTimeoutMs": idle_timeout_ms or None},
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

    def get_info(self) -> SandboxInfo:
        """Get metadata and status information about this sandbox."""
        import httpx

        res = httpx.get(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}",
            headers=self._config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

        return _to_sandbox_info(res.json())

    def get_host(self, port: int) -> str:
        """
        Publish a port on a public HTTPS hostname and return the hostname
        (without scheme).

        The port is private: requests need :attr:`access_token` (set by this
        call) as the ``X-Lizard-Access-Token`` header, or ``?lizard_token=<token>``
        in a browser. :meth:`expose_port` returns the token and a ready-made
        browser URL together.

        :param port: Port number the service is listening on inside the sandbox.

        Example::

            # Start an HTTP server on port 3000 before exposing it.
            hostname = sandbox.get_host(3000)
            httpx.get(f"https://{hostname}/", headers={"X-Lizard-Access-Token": sandbox.access_token})
        """
        return self.expose_port(port).hostname

    def expose_port(self, port: int) -> ExposedPort:
        """
        Publish a port and return everything needed to reach it: the hostname, a
        browser ``url`` that carries the token, and the ``access_token`` for API
        clients.

        Example::

            exposed = sandbox.expose_port(3000)
            print(exposed.url)  # open in a browser
            httpx.get(f"https://{exposed.hostname}/api",
                      headers={"X-Lizard-Access-Token": exposed.access_token})
        """
        import httpx

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self.sandbox_id)}/expose/{_q(port)}",
            headers=self._config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)
        body = res.json()
        token = body.get("accessToken") or ""
        if token:
            self.access_token = token
        return ExposedPort(
            hostname=body["hostname"],
            url=body.get("url") or f"https://{body['hostname']}",
            port=body.get("port", port),
            access_token=token,
        )

    def _platform(self):
        """This sandbox's HTTP client, reused across calls (one connection pool)."""
        from ..platform.client import PlatformClient
        if self._pc is None:
            self._pc = PlatformClient(self._config)
        return self._pc

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, *_: Any) -> None:
        try:
            self.kill()
        finally:
            self.close()

    def fork(self, *, count: int = 1, timeout_ms: int = 0) -> "list[ForkResult]":
        """Copy this running sandbox's files into ``count`` new sandboxes (1-100).

        Each copy boots fresh with the source's files, size, env and network: no
        memory and no running processes are copied, so start processes or re-run
        setup steps in each copy. Each copy is billed like its source. The source
        keeps running, with its id and expiration (it is frozen for a moment during
        the capture). Each copy counts as a sandbox start, so the account's
        running-sandbox limit is the real cap.

        Returns one :class:`ForkResult` per requested fork, in order: its
        ``sandbox`` (a handle like this one) and ``info``, or ``error`` for a copy
        that could not be made (e.g. the account's sandbox limit). A sandbox with
        a volume attached cannot be forked (:class:`~lizard.ConflictError`, 409).

        :param timeout_ms: Lifetime of each fork; 0 (the default) uses the
            source's timeout. On the Pro trial at most 1 hour (more raises 403
            ``TRIAL_SANDBOX_LIFETIME``; an inherited one is cut to 1 hour).

        Example::

            for f in sandbox.fork(count=2):
                if f.sandbox:
                    f.sandbox.process.exec_("echo hi")
        """
        result = self._platform().post(f"/api/sandboxes/{_q(self.sandbox_id)}/fork", {"count": count, "timeoutMs": timeout_ms})
        out: list[ForkResult] = []
        for entry in result if isinstance(result, list) else []:
            info = entry.get("sandbox") if isinstance(entry, dict) else None
            sid = (info or {}).get("sandboxId") or (info or {}).get("id")
            if not sid:
                out.append(ForkResult(error=(entry or {}).get("error") or "fork failed"))
                continue
            out.append(ForkResult(
                sandbox=type(self)(sid, api_key=self._config.api_key, api_url=self._config.api_url),
                info=_to_sandbox_info({**info, "sandboxId": sid}),
            ))
        return out

    def snapshot(self, name: str | None = None, *, pool_size: int = 5, scope: SnapshotScope | None = None,
                 full: bool = False, fast: bool = False, account_wide: bool | None = None) -> SandboxSnapshot:
        """Save this sandbox as a private snapshot.

        It saves the files: about a second whatever the RAM, and sandboxes started from it boot
        fresh with them. ``full`` and ``fast`` are deprecated and ignored (memory snapshots are
        off). Start copies with :meth:`restore`, in this sandbox's project: a snapshot
        restores only in its own project. The source keeps running. Firecracker snapshots
        ignore ``pool_size``. ``scope`` is deprecated, ignored and not sent.

        ``account_wide=True`` makes it account-wide: restorable in any project of any workspace
        with the same owner, in the same region (default: only in its own project). An account
        that may not make one gets 403 (``code`` ``ACCOUNT_SNAPSHOTS_NOT_ALLOWED``).
        """
        # scope, full and fast are not sent: every snapshot restores only in its own project, and
        # memory snapshots are off (the platform's default, files only, applies).
        body: dict = {"name": name if name is not None else f"Snapshot {self.sandbox_id}", "poolSize": pool_size}
        if account_wide is not None:
            body["accountWide"] = account_wide
        # The server allows a snapshot 10 minutes; a little more here.
        return self._platform().post(f"/api/sandboxes/{_q(self.sandbox_id)}/snapshot", body, timeout=11 * 60)

    def wait_for_status(self, status: Literal["paused", "running"], *, wait_timeout_ms: int = 600_000) -> SandboxInfo:
        from ..errors import ConflictError, TimeoutError
        deadline = time.monotonic() + wait_timeout_ms / 1000
        while True:
            info = self.get_info()
            if info.status == status:
                return info
            if info.pause_error or info.status in ("failed", "stopped", "deleted"):
                raise ConflictError(info.pause_error or f"Sandbox is {info.status}")
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Sandbox did not become {status} within the wait timeout")
            time.sleep(min(1, max(0, deadline - time.monotonic())))

    def unexpose(self, port: int) -> None:
        """Unpublish a port exposed with :meth:`get_host` / :meth:`expose_port`."""
        self._platform().delete(f"/api/sandboxes/{_q(self.sandbox_id)}/expose/{_q(port)}")

    def logs(self, *, tail: int | None = None):
        """Stream the sandbox's logs. Not available yet
        (:class:`~lizard.LizardError`, 501)."""
        from ..platform.client import query
        return self._platform().events(query(f"/api/sandboxes/{_q(self.sandbox_id)}/logs", tail=tail))

    def close(self) -> None:
        """Release this handle's HTTP connections. The sandbox keeps running."""
        for owner in (self, self.desktop):
            pc = getattr(owner, "_pc", None)
            if pc is not None:
                pc.close()
                owner._pc = None

    @classmethod
    def snapshots(cls, project_id: str, *, api_key: str | None = None, api_url: str | None = None) -> list[SandboxSnapshot]:
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.get(f"/api/projects/{segment(project_id)}/snapshots")

    @classmethod
    def my_snapshots(cls, *, api_key: str | None = None, api_url: str | None = None) -> list[SandboxSnapshot]:
        """Every snapshot you took, across all your workspaces and projects."""
        from ..platform.client import PlatformClient
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.get("/api/sandbox-snapshots")

    @classmethod
    def get_snapshot(cls, snapshot_id: str, *, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.get(f"/api/sandbox-snapshots/{segment(snapshot_id)}")

    @classmethod
    def restore(cls, snapshot_id: str, *, timeout_ms: int = DEFAULT_SANDBOX_TIMEOUT_MS, on_timeout: Literal["delete", "pause"] | None = None, idle_timeout_ms: int | None = None, project_id: str | None = None, volume_id: str | None = None, size: Literal["nano", "mini", "small", "medium", "large", "big"] | None = None, api_key: str | None = None, api_url: str | None = None) -> "Sandbox":
        """Start a new sandbox from a snapshot, in its own region and, by default, its own
        project. An account-wide snapshot (``accountWide``) may be started in any project of any
        workspace with the same owner: pass that ``project_id``. A ``project_id`` for any other
        project fails with 403 (``SNAPSHOT_SCOPE``). ``volume_id`` mounts that
        volume at ``/workspace`` (a Firecracker snapshot of a sandbox that had no volume
        attached; the volume must be in the snapshot's project and region). ``size`` starts it at
        another size: a snapshot taken since 2026-11-11 starts at any size, an older one keeps its
        own (the sandbox's ``size`` shows which it got)."""
        from ..platform.client import PlatformClient
        snapshot = cls.get_snapshot(snapshot_id, api_key=api_key, api_url=api_url)
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as client:
            body = {"snapshotId": snapshot_id, "region": snapshot["region"], "timeoutMs": timeout_ms}
            if on_timeout:
                body["onTimeout"] = on_timeout
            if idle_timeout_ms:
                body["idleTimeoutMs"] = idle_timeout_ms
            project = project_id or (None if volume_id else snapshot["projectId"])
            if project:
                body["projectId"] = project
            if volume_id:
                body["volumeId"] = volume_id
            if size:
                body["size"] = size
            result = client.post("/api/sandboxes", body)
        return cls(result.get("sandboxId") or result["id"], api_key=api_key, api_url=api_url)

    # ── schedules ─────────────────────────────────────────────────────────
    @staticmethod
    def _schedule_body(every=None, cron=None, timezone=None, prompt=None, command=None, agent=None, model=None,
                       reasoning_effort=None, timeout_seconds=None, keep_memory=None, name=None, enabled=None,
                       at=None, webhook=None, new_webhook_url=None) -> dict:
        body = {"every": every, "cron": cron, "timezone": timezone, "prompt": prompt, "command": command, "agent": agent,
                "model": model, "reasoningEffort": reasoning_effort, "timeoutSeconds": timeout_seconds,
                # Memory pauses are off: keep_memory=True is deprecated and not sent.
                "keepMemory": False if keep_memory is False else None, "name": name, "enabled": enabled,
                "at": at, "webhook": webhook or None, "newWebhookUrl": new_webhook_url or None}
        return {k: v for k, v in body.items() if v is not None}

    def schedule(self, *, every: str | int | None = None, cron: str | None = None, timezone: str | None = None,
                 prompt: str | None = None, command: str | None = None, agent: str | None = None, model: str | None = None,
                 reasoning_effort: str | None = None, timeout_seconds: int | None = None, keep_memory: bool | None = None,
                 name: str | None = None, enabled: bool | None = None, at: str | None = None, webhook: bool | None = None) -> dict:
        """Run a prompt or a command in this sandbox on a schedule, once at a time or on a webhook. Each run wakes the sandbox if it
        is paused, runs, and puts it back to sleep (files only; ``keep_memory`` is deprecated and ignored); a sandbox that
        was already running is left running. You pay only while it is awake.

        ``every="5m"`` or ``cron="*/5 * * * *"`` (with ``timezone``); ``prompt`` (the coding agent, a
        new conversation each run) or ``command`` (shell, in /workspace; success = exit code 0).

        ``at`` runs once: ``"2027-01-31T14:30:00Z"``, or in ``timezone`` ``"2027-01-31T14:30"`` or ``"14:30"``
        (the next one). ``webhook=True`` runs on each POST to the ``webhookUrl`` of the answer: a command finds
        what was sent in the file ``$LIZARD_EVENTS`` (a JSON array), a prompt at its end.
        ``update_schedule(id, new_webhook_url=True)`` replaces that address.

            sandbox.schedule(every="5m", prompt="Continue the research in /workspace/research")
            sandbox.schedule(cron="0 9 * * mon-fri", timezone="Europe/Berlin", command="./report.sh")
            sandbox.schedule(at="14:30", timezone="Europe/Berlin", prompt="Go on with TODO.md")
            sandbox.schedule(webhook=True, command='python3 on_event.py "$LIZARD_EVENTS"')["webhookUrl"]
        """
        body = self._schedule_body(every, cron, timezone, prompt, command, agent, model, reasoning_effort,
                                   timeout_seconds, keep_memory, name, enabled, at, webhook)
        return self._platform().post(f"/api/sandboxes/{_q(self.sandbox_id)}/schedules", body)

    def schedules(self) -> list[dict]:
        """This sandbox's schedules."""
        return self._platform().get(f"/api/sandboxes/{_q(self.sandbox_id)}/schedules")["schedules"]

    @classmethod
    def list_schedules(cls, *, sandbox_id: str | None = None, api_key: str | None = None, api_url: str | None = None) -> list[dict]:
        """Every schedule you can see, or one sandbox's."""
        from ..platform.client import PlatformClient, query
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.get(query("/api/sandbox-schedules", sandboxId=sandbox_id))["schedules"]

    @classmethod
    def get_schedule(cls, schedule_id: str, *, api_key: str | None = None, api_url: str | None = None) -> dict:
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.get(f"/api/sandbox-schedules/{segment(schedule_id)}")

    @classmethod
    def update_schedule(cls, schedule_id: str, *, api_key: str | None = None, api_url: str | None = None, **changes: Any) -> dict:
        """Change any setting (same names as ``schedule``); ``enabled=False`` switches it off."""
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.patch(f"/api/sandbox-schedules/{segment(schedule_id)}", cls._schedule_body(**changes))

    @classmethod
    def delete_schedule(cls, schedule_id: str, *, api_key: str | None = None, api_url: str | None = None):
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.delete(f"/api/sandbox-schedules/{segment(schedule_id)}")

    @classmethod
    def run_schedule(cls, schedule_id: str, *, api_key: str | None = None, api_url: str | None = None) -> dict:
        """Run the schedule now (within a few seconds); also switches it back on."""
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.post(f"/api/sandbox-schedules/{segment(schedule_id)}/run", {})

    @classmethod
    def schedule_runs(cls, schedule_id: str, *, limit: int = 20, api_key: str | None = None, api_url: str | None = None) -> list[dict]:
        """The schedule's recent runs, newest first: status, output, error, exitCode, durationMs."""
        from ..platform.client import PlatformClient, query, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.get(query(f"/api/sandbox-schedules/{segment(schedule_id)}/runs", limit=limit))["runs"]

    @classmethod
    def set_snapshot_scope(cls, snapshot_id: str, scope: SnapshotScope, *, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        """Deprecated: changes nothing, since every snapshot restores only in its own project.

        Kept so old code keeps running. The server accepts the call and returns the snapshot
        as it is, with ``scope`` ``"project"``."""
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.patch(f"/api/sandbox-snapshots/{segment(snapshot_id)}", {"scope": scope})

    @classmethod
    def set_snapshot_account_wide(cls, snapshot_id: str, account_wide: bool, *, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        """Turn account-wide on or off for an existing snapshot. Account-wide: restorable in any
        project of any workspace with the same owner, in the same region. Off: only in its own
        project. An account that may not make one gets 403 (``code``
        ``ACCOUNT_SNAPSHOTS_NOT_ALLOWED``).

            Sandbox.set_snapshot_account_wide(snapshot["id"], True)
        """
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.patch(f"/api/sandbox-snapshots/{segment(snapshot_id)}", {"accountWide": account_wide})

    @classmethod
    def set_snapshot_warm_pool(cls, snapshot_id: str, pool_size: int, *, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.patch(f"/api/sandbox-snapshots/{segment(snapshot_id)}", {"poolSize": pool_size})

    @classmethod
    def pause_snapshot(cls, snapshot_id: str, *, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        """Release idle warm copies of an older snapshot, preserving saved state and claimed sandboxes.
        Firecracker snapshots have no warm copies."""
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.post(f"/api/sandbox-snapshots/{segment(snapshot_id)}/pause", {})

    @classmethod
    def resume_snapshot(cls, snapshot_id: str, *, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.post(f"/api/sandbox-snapshots/{segment(snapshot_id)}/resume", {})

    @classmethod
    def wait_for_snapshot(cls, snapshot_id: str, *, wait_timeout_ms: int = 900_000, api_key: str | None = None, api_url: str | None = None) -> SandboxSnapshot:
        from ..errors import ConflictError, TimeoutError
        deadline = time.monotonic() + wait_timeout_ms / 1000
        while True:
            snapshot = cls.get_snapshot(snapshot_id, api_key=api_key, api_url=api_url)
            if snapshot["status"] == "ready" and snapshot.get("readyCount", 0) >= max(1, snapshot.get("poolSize", 1)):
                return snapshot
            if snapshot["status"] in ("failed", "paused", "suspended"):
                raise ConflictError(snapshot.get("error") or f"Snapshot is {snapshot['status']}")
            if time.monotonic() >= deadline:
                raise TimeoutError("Snapshot did not become ready within the wait timeout")
            time.sleep(min(1, max(0, deadline - time.monotonic())))

    @classmethod
    def delete_snapshot(cls, snapshot_id: str, *, api_key: str | None = None, api_url: str | None = None):
        from ..platform.client import PlatformClient, segment
        with PlatformClient(ConnectionConfig(api_key=api_key, api_url=api_url)) as pc:
            return pc.delete(f"/api/sandbox-snapshots/{segment(snapshot_id)}")
