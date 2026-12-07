from __future__ import annotations
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .client import PlatformClient


@dataclass
class RunnerSizeCapacity:
    #: small | medium | large | big
    size: str
    #: The ``runs-on`` label, e.g. ``lizard-small-ubuntu-2404``.
    label: str
    vcpus: int
    #: Your jobs of this size running now.
    active: int
    #: Your jobs of this size waiting for a runner.
    queued: int
    oldest_queue_wait_seconds: int | None
    #: How many more jobs of this size would start at once if dispatched now (an estimate, not a reservation).
    available: int
    #: When ``available`` is 0: what holds a new job back
    #: (not-enabled, trial, account-jobs, account-vcpu, pool).
    limited_by: str | None
    #: On the trial: jobs of this size the trial has left.
    trial_jobs_left: int | None = None

    @classmethod
    def _from_dict(cls, d: dict) -> "RunnerSizeCapacity":
        return cls(
            size=d["size"], label=d["label"], vcpus=int(d["vcpus"]),
            active=int(d.get("active", 0)), queued=int(d.get("queued", 0)),
            oldest_queue_wait_seconds=d.get("oldestQueueWaitSeconds"),
            available=int(d.get("available", 0)), limited_by=d.get("limitedBy"),
            trial_jobs_left=d.get("trialJobsLeft"),
        )


@dataclass
class RunnerCapacity:
    #: False when GitHub Actions runners are not on for this account.
    enabled: bool
    #: When this was measured (ISO).
    at: str
    vcpu_active: int
    vcpu_limit: int
    jobs_active: int
    jobs_limit: int
    vcpu_queued: int
    jobs_queued: int
    oldest_queue_wait_seconds: int | None
    trial: bool
    sizes: list[RunnerSizeCapacity] = field(default_factory=list)
    #: The shared runner pool, all accounts: vcpus, vcpuUsed, vcpuFree, updatedAt, regions.
    pool: dict = field(default_factory=dict)

    def size(self, name: str) -> RunnerSizeCapacity | None:
        """The entry for one size (small, medium, large, big) or its ``runs-on`` label."""
        return next((s for s in self.sizes if s.size == name or s.label == name), None)

    @classmethod
    def _from_dict(cls, d: dict) -> "RunnerCapacity":
        a = d.get("account") or {}
        return cls(
            enabled=bool(d.get("enabled")), at=d.get("at", ""),
            vcpu_active=int(a.get("vcpuActive", 0)), vcpu_limit=int(a.get("vcpuLimit", 0)),
            jobs_active=int(a.get("jobsActive", 0)), jobs_limit=int(a.get("jobsLimit", 0)),
            vcpu_queued=int(a.get("vcpuQueued", 0)), jobs_queued=int(a.get("jobsQueued", 0)),
            oldest_queue_wait_seconds=a.get("oldestQueueWaitSeconds"), trial=bool(a.get("trial")),
            sizes=[RunnerSizeCapacity._from_dict(s) for s in d.get("sizes") or []],
            pool=d.get("pool") or {},
        )


class GitHubActionsAPI:
    """
    GitHub Actions jobs on Lizard runners (``runs-on: lizard-<size>-ubuntu-2404``).
    Needs a key with no scopes.
    """

    def __init__(self, client: "PlatformClient") -> None:
        self._client = client

    def capacity(self) -> RunnerCapacity:
        """
        What one more job of each runner size would get if dispatched now: for a CI
        router that picks a job's ``runs-on`` label (your own runners, Lizard, another
        provider) before GitHub dispatches it::

            cap = lizard.github_actions.capacity()
            medium = cap.size("medium")
            label = medium.label if medium.available > 0 else "other-provider-label"
        """
        return RunnerCapacity._from_dict(self._client.get("/api/gha/capacity"))
