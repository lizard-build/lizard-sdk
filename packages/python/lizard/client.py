from __future__ import annotations

from typing import Literal

from .config import ConnectionConfig
from .platform.storage import StorageAPI
from .platform.github import GitHubAPI
from .platform.github_actions import GitHubActionsAPI
from .platform.git import GitAPI
from .platform.browsers import BrowsersAPI
from .errors import LizardError
from .platform import (
    AddonsAPI,
    ApiKeysAPI,
    BillingAPI,
    DomainsAPI,
    MetricsAPI,
    PlatformClient,
    ProjectsAPI,
    RegionsAPI,
    SecretsAPI,
    ServicesAPI,
    WorkspacesAPI,
)
from .project import resolve_project_id
from .sandbox import Sandbox, SandboxInfo
from .volume import Volume, VolumeInfo
from .shared_volume import SharedVolume, SharedVolumeAttachment, SharedVolumeInfo


class Lizard:
    """
    The Lizard client — entry point for the platform and sandbox APIs.

    When ``project`` is set the client is pinned to one project; every sandbox
    it creates is attributed to that project. ``project`` is optional when using
    only the platform namespace (``lizard.projects``, ``lizard.services``, …).

    Example (sandbox)::

        from lizard import Lizard

        lizard = Lizard(project="my-project")  # api_key from LIZARD_API_KEY
        sandbox = lizard.create("base")
        sandbox.process.exec_("echo hello")
        sandbox.kill()

    Example (platform API)::

        from lizard import Lizard

        lz = Lizard()
        projects = lz.projects.list()
        deploy = lz.services.upload(project_id=projects[0].id, name="api", source=data)
        result = deploy.wait()
        print("URL:", result["url"])
    """

    def __init__(
        self,
        *,
        project: str | None = None,
        api_key: str | None = None,
        api_url: str | None = None,
        timeout_ms: int | None = None,
        git_url: str | None = None,
    ):
        self._config = ConnectionConfig(api_key=api_key, api_url=api_url, timeout_ms=timeout_ms)
        self._project_ref = project

        _pc = PlatformClient(self._config)
        self._pc = _pc
        #: Create, list and delete workspaces -- the top of the ownership tree.
        self.workspaces = WorkspacesAPI(_pc)
        #: Mint and revoke API keys, including keys scoped to one workspace/project.
        self.api_keys = ApiKeysAPI(_pc)
        #: List the regions workloads can be placed in.
        self.regions = RegionsAPI(_pc)
        #: Account balance, burn rate and transactions.
        self.billing = BillingAPI(_pc)
        #: Persistent volumes in this client's project.
        self.volumes = _ProjectVolumes(self)
        #: Shared volumes in this client's project: one disk several running sandboxes mount.
        self.shared_volumes = _ProjectSharedVolumes(self)
        self.projects = ProjectsAPI(_pc)
        self.services = ServicesAPI(_pc)
        self.addons = AddonsAPI(_pc)
        self.secrets = SecretsAPI(_pc)
        self.domains = DomainsAPI(_pc)
        self.metrics = MetricsAPI(_pc)
        self.storage = StorageAPI(_pc)
        self.github = GitHubAPI(_pc)
        #: GitHub Actions on Lizard runners: ``capacity()`` before dispatching a job.
        self.github_actions = GitHubActionsAPI(_pc)
        #: Lizard Git (lizard.build/git): repositories, issues, pull requests, reviews, CI runs,
        #: releases, webhooks, branch rules. Needs a key with no scopes. ``git_url`` (or
        #: LIZARD_GIT_URL) points it elsewhere.
        self.git = GitAPI(self._config, git_url)
        #: Lizard Browsers: Chrome in the cloud, driven over the Chrome DevTools Protocol
        #: (Playwright, Puppeteer), with residential proxies, saved profiles and CAPTCHA
        #: solving. New browsers and profiles go to this client's ``project`` when one is set.
        self.browsers = BrowsersAPI(_pc, lambda: self.project_id() if self._project_ref else None)

    def project_id(self) -> str:
        """Resolve the client's project reference to a stable project ID (cached)."""
        if not self._project_ref:
            raise LizardError("No project set. Pass project= to Lizard() for sandbox operations.")
        return resolve_project_id(self._project_ref, self._config)

    def create(
        self,
        template: str | None = None,
        *,
        snapshot_id: str | None = None,
        size: Literal["nano", "mini", "small", "medium", "large", "big"] | None = None,
        timeout_ms: int | None = None,
        metadata: dict[str, str] | None = None,
        envs: dict[str, str] | None = None,
        region: str | None = None,
        volume_id: str | None = None,
        volume_name: str | None = None,
        lizard_token: str | None = None,
        environment: str | None = None,
        on_timeout: Literal["delete", "pause"] | None = None,
        idle_timeout_ms: int | None = None,
    ) -> Sandbox:
        """Create a new sandbox in this client's project.

        :param size: ``"nano"`` (0.5 vCPU / 1 GB, $0.00405/h; one vCPU held
            to half a core; ``base``, ``claude`` and ``codex`` templates only),
            ``"mini"`` (1 vCPU / 2 GB, $0.0081/h; ``base``, ``claude``,
            ``codex`` and ``interpreter`` templates only), ``"small"`` (2 vCPU /
            4 GB, $0.0162/h), ``"medium"`` (4 vCPU / 8 GB, $0.0324/h, the
            default), ``"large"`` (8 vCPU / 16 GB, $0.0648/h) or ``"big"``
            (16 vCPU / 32 GB, $0.1296/h; paid plans only; ``base``, ``claude``,
            ``codex``, ``interpreter`` and ``desktop`` templates only). Nano,
            Mini and Big take no volume. Billed flat per second of running
            time; ignored with ``snapshot_id``, which runs at the source
            sandbox's size and is billed flat at that size. The Pro trial runs
            1 Small, 2 Mini and 2 Nano at a time, in US regions only (no size =
            ``"small"`` there); Medium, Large and Big unlock after the first
            payment. Until then ``"medium"`` raises ``AuthenticationError``
            (HTTP 403, ``code`` ``TRIAL_SANDBOX_SIZE``), ``"large"`` or
            ``"big"`` the same with ``SANDBOX_SIZE_NOT_ALLOWED``, another region
            ``TRIAL_SANDBOX_REGION``, and a second Small or a
            third Mini or Nano ``TRIAL_SIZE_RUNNING`` (pause or delete one
            first).
        :param timeout_ms: Sandbox lifetime in milliseconds (default 5 minutes;
            ``0`` = no deadline). On the Pro trial a sandbox lives 1 hour at
            most, then it is deleted: ``0`` gets 1 hour, and more than 3,600,000
            raises ``AuthenticationError`` (HTTP 403, ``code``
            ``TRIAL_SANDBOX_LIFETIME``).
        """
        return Sandbox.create(
            template,
            snapshot_id=snapshot_id,
            size=size,
            api_key=self._config.api_key,
            api_url=self._config.api_url,
            timeout_ms=timeout_ms if timeout_ms is not None else self._config.timeout_ms,
            metadata=metadata,
            envs=envs,
            region=region,
            volume_id=volume_id,
            volume_name=volume_name,
            lizard_token=lizard_token,
            environment=environment,
            on_timeout=on_timeout,
            idle_timeout_ms=idle_timeout_ms,
            project_id=self.project_id(),
        )

    def connect(self, sandbox_id: str) -> Sandbox:
        """Connect to an existing sandbox by ID. Raises NotFoundError if gone."""
        return Sandbox.connect(
            sandbox_id, api_key=self._config.api_key, api_url=self._config.api_url
        )

    def list(self) -> list[SandboxInfo]:
        """List running sandboxes for the authenticated account."""
        return Sandbox.list(api_key=self._config.api_key, api_url=self._config.api_url)

    def whoami(self) -> dict:
        """The account this credential belongs to -- the SDK's ``lizard whoami``.

        A **scoped** key never learns whose account it is: it gets only
        ``scoped: True`` and its ``scopes``, each project or workspace with its name.
        No id, username, avatar, email, balance or plan -- a scoped key is meant to be
        handed to someone who is not the account's member, or injected into a sandbox.
        An unscoped key or a session sees the full account.

        Reading back ``scopes`` is the cheapest way to answer "what can this key
        reach".
        """
        return self._pc.get("/api/auth/me")

    @property
    def platform(self) -> PlatformClient:
        """The underlying HTTP client, for endpoints this SDK does not wrap yet."""
        return self._pc


class _ProjectVolumes:
    """Volume calls bound to a client's project -- the same as the :class:`Volume`
    classmethods, minus the ``project_id`` argument. Reached as ``lizard.volumes``.

    Example::

        lizard = Lizard(project="my-project")
        vol = lizard.volumes.get_or_create("scratch", size_gb=10)
        sb = lizard.create("codex", volume_name="scratch")
    """

    def __init__(self, parent: "Lizard") -> None:
        self._parent = parent

    def _kw(self) -> dict:
        return {
            "api_key": self._parent._config.api_key,
            "api_url": self._parent._config.api_url,
        }

    def create(self, name: str, *, size_gb: int = 5, region: str | None = None) -> Volume:
        return Volume.create(
            self._parent.project_id(), name, size_gb=size_gb, region=region, **self._kw()
        )

    def get_or_create(self, name: str, *, size_gb: int = 5, region: str | None = None) -> Volume:
        return Volume.get_or_create(
            self._parent.project_id(), name, size_gb=size_gb, region=region, **self._kw()
        )

    def get(self, name_or_id: str) -> Volume:
        return Volume.get(self._parent.project_id(), name_or_id, **self._kw())

    def list(self) -> list[VolumeInfo]:
        return Volume.list(self._parent.project_id(), **self._kw())

    def resize(self, name_or_id: str, size_gb: int) -> VolumeInfo:
        """Resize a volume -- see :meth:`Volume.resize` (a Firecracker volume can only grow)."""
        return Volume.resize(self._parent.project_id(), name_or_id, size_gb, **self._kw())

    def delete(self, name_or_id: str) -> None:
        # Volume.remove is the classmethod; Volume.delete is the instance method and
        # takes a project_id, so calling it here raised "unexpected keyword argument
        # 'api_key'". lizard.volumes.delete(name) is the name that matches the JS SDK.
        Volume.remove(self._parent.project_id(), name_or_id, **self._kw())


class _ProjectSharedVolumes:
    """:class:`SharedVolume` calls bound to a client's project. Reached as
    ``lizard.shared_volumes``.

    Example::

        vol = lizard.shared_volumes.create("team", size_gb=20)
        lizard.shared_volumes.attach(vol.id, sandbox.sandbox_id, path="/mnt/team")
    """

    def __init__(self, parent: "Lizard") -> None:
        self._parent = parent

    def _kw(self) -> dict:
        return {"api_key": self._parent._config.api_key, "api_url": self._parent._config.api_url}

    def create(self, name: str, *, size_gb: int, region: str = "us-east-1") -> SharedVolumeInfo:
        return SharedVolume.create(self._parent.project_id(), name, size_gb=size_gb, region=region, **self._kw())

    def list(self) -> list[SharedVolumeInfo]:
        return SharedVolume.list(self._parent.project_id(), **self._kw())

    def get(self, volume_id: str) -> SharedVolumeInfo:
        return SharedVolume.get(volume_id, **self._kw())

    def attach(self, volume_id: str, sandbox_id: str, *, path: str, read_only: bool = False) -> SharedVolumeAttachment:
        return SharedVolume.attach(volume_id, sandbox_id, path=path, read_only=read_only, **self._kw())

    def detach(self, volume_id: str, sandbox_id: str) -> None:
        SharedVolume.detach(volume_id, sandbox_id, **self._kw())

    def delete(self, volume_id: str) -> None:
        SharedVolume.delete(volume_id, **self._kw())
