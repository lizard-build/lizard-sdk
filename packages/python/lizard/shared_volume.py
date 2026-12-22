from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import ConnectionConfig, HTTP_TIMEOUT_S
from .config import path_segment as _q


@dataclass
class SharedVolumeAttachment:
    """Where one sandbox mounts a shared volume."""

    id: str
    volume_id: str
    sandbox_id: str
    #: Where it is mounted in the sandbox, e.g. ``/mnt/team``.
    path: str
    read_only: bool
    #: ``False`` while a resumed sandbox has not mounted it again yet.
    mounted: bool
    created_at: str
    #: Why the last mount failed, when it did.
    last_error: str | None = None


@dataclass
class SharedVolumeInfo:
    id: str
    name: str
    project_id: str
    region: str
    size_gb: int
    created_at: str
    attachments: list[SharedVolumeAttachment] = field(default_factory=list)


def _attachment(d: dict[str, Any]) -> SharedVolumeAttachment:
    return SharedVolumeAttachment(
        id=d["id"], volume_id=d["volumeId"], sandbox_id=d["sandboxId"], path=d["path"],
        read_only=bool(d.get("readOnly")), mounted=bool(d.get("mounted")),
        created_at=d["createdAt"], last_error=d.get("lastError"),
    )


def _info(d: dict[str, Any]) -> SharedVolumeInfo:
    return SharedVolumeInfo(
        id=d["id"], name=d["name"], project_id=d["projectId"], region=d["region"],
        size_gb=d["sizeGb"], created_at=d["createdAt"],
        attachments=[_attachment(a) for a in d.get("attachments") or []],
    )


def _call(method: str, path: str, api_key: str | None, api_url: str | None, body: dict[str, Any] | None = None) -> Any:
    import httpx

    config = ConnectionConfig(api_key=api_key, api_url=api_url)
    # Mounting waits for the sandbox, up to a minute.
    res = httpx.request(method, f"{config.api_url}{path}", headers=config.headers,
                        timeout=max(HTTP_TIMEOUT_S, 90), **({} if body is None else {"json": body}))
    if not res.is_success:
        from .errors import handle_api_error
        handle_api_error(res.status_code, res.text)
    return res.json()


class SharedVolume:
    """A shared volume: one disk that several running sandboxes of a project mount at the
    same time, unlike a :class:`~lizard.Volume`, which one sandbox has at a time. It is
    attached to a sandbox that already runs, at a path you choose.

    It is reached over the network: good for large files and for passing results between
    sandboxes, slow for many small files (``node_modules``, git checkouts, builds). There is
    one copy of the data and no backup, and a sandbox snapshot does not include it.
    """

    @staticmethod
    def create(project_id: str, name: str, *, size_gb: int, region: str = "us-east-1",
               api_key: str | None = None, api_url: str | None = None) -> SharedVolumeInfo:
        """Create one of 1 to 100 GB. The size is fixed, and all of it is billed until it is deleted.

        Raises :class:`~lizard.ConflictError` if the project has one with this name, or the
        account is at its limit. ``us-east-1`` is the only region with shared volumes.
        """
        return _info(_call("POST", "/api/shared-volumes", api_key, api_url,
                           {"projectId": project_id, "name": name, "sizeGb": size_gb, "region": region}))

    @staticmethod
    def list(project_id: str, *, api_key: str | None = None, api_url: str | None = None) -> "list[SharedVolumeInfo]":
        """The project's shared volumes and the sandboxes that mount them."""
        return [_info(v) for v in _call("GET", f"/api/shared-volumes?projectId={_q(project_id)}", api_key, api_url)["volumes"]]

    @staticmethod
    def get(volume_id: str, *, api_key: str | None = None, api_url: str | None = None) -> SharedVolumeInfo:
        return _info(_call("GET", f"/api/shared-volumes/{_q(volume_id)}", api_key, api_url))

    @staticmethod
    def attach(volume_id: str, sandbox_id: str, *, path: str, read_only: bool = False,
               api_key: str | None = None, api_url: str | None = None) -> SharedVolumeAttachment:
        """Mount it in a running sandbox of the same project and region. A resumed sandbox
        gets it back by itself. ``read_only`` is enforced on the volume's side."""
        return _attachment(_call("POST", f"/api/sandboxes/{_q(sandbox_id)}/shared-volumes", api_key, api_url,
                                 {"volumeId": volume_id, "path": path, **({"readOnly": True} if read_only else {})}))

    @staticmethod
    def detach(volume_id: str, sandbox_id: str, *, api_key: str | None = None, api_url: str | None = None) -> None:
        """Unmount it from a sandbox; pending writes are saved first and the files stay on the volume."""
        _call("DELETE", f"/api/sandboxes/{_q(sandbox_id)}/shared-volumes/{_q(volume_id)}", api_key, api_url)

    @staticmethod
    def delete(volume_id: str, *, api_key: str | None = None, api_url: str | None = None) -> None:
        """Delete it and every file on it. Raises :class:`~lizard.ConflictError` while a sandbox mounts it."""
        _call("DELETE", f"/api/shared-volumes/{_q(volume_id)}", api_key, api_url)
