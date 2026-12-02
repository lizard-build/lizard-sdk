"""OpenAI Agents SDK sandbox client and session backed by Lizard Sandboxes.

Each session is one Lizard sandbox: a Firecracker microVM with its own kernel.
The client creates it through the same API calls as :class:`lizard.Sandbox`,
runs commands and file operations in it, and deletes it when the run ends.

Supported: commands (``exec``), file reads and writes, ``running``, workspace
persistence and hydration through tar, resume of a saved session state. Not
supported, and refused with a ``ConfigurationError`` instead of being run some
other way: PTY sessions, exposed ports, manifest mounts, manifest users and
groups, and running a command or file operation as another user.

The underscored base-class hooks used here (``_exec_internal``,
``_prepare_backend_workspace``, ``_shutdown_backend``) are tested against the
openai-agents range pinned in ``pyproject.toml``.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import uuid
from pathlib import Path
from typing import Literal

import httpx
from pydantic import ConfigDict, Field

from agents.sandbox.errors import (
    ConfigurationError,
    ErrorCode,
    ExecTimeoutError,
    ExecTransportError,
    WorkspaceArchiveReadError,
    WorkspaceArchiveWriteError,
    WorkspaceReadNotFoundError,
    WorkspaceStartError,
    WorkspaceWriteTypeError,
)
from agents.sandbox.manifest import Manifest
from agents.sandbox.session import SandboxSession, SandboxSessionState
from agents.sandbox.session.base_sandbox_session import BaseSandboxSession
from agents.sandbox.session.dependencies import Dependencies
from agents.sandbox.session.manager import Instrumentation
from agents.sandbox.session.sandbox_client import BaseSandboxClient, BaseSandboxClientOptions
from agents.sandbox.snapshot import SnapshotBase, SnapshotSpec, resolve_snapshot
from agents.sandbox.types import ExecResult, User
from agents.sandbox.util.retry import TRANSIENT_HTTP_STATUS_CODES
from agents.sandbox.util.tar_utils import UnsafeTarMemberError, validate_tar_bytes
from agents.sandbox.workspace_paths import posix_path_for_error, sandbox_path_str

from ..config import ConnectionConfig
from ..errors import ConflictError, LizardError, NotFoundError
from ..project import resolve_project_id
from ..sandbox import Sandbox

__all__ = [
    "LizardSandboxClient",
    "LizardSandboxClientOptions",
    "LizardSandboxSession",
    "LizardSandboxSessionState",
]

logger = logging.getLogger(__name__)

BACKEND_ID = "lizard"

#: Sandbox lifetime when the options do not set one: 1 hour, the longest a trial
#: sandbox may live. The run deletes the sandbox when it ends either way.
DEFAULT_SANDBOX_TIMEOUT_S = 3600

#: The platform ends any command after 600 s, so a command with no timeout of its
#: own gets 600 s, and a longer timeout is cut to that.
MAX_EXEC_TIMEOUT_S = 600.0

#: One file read returns at most 15 MiB (HTTP 413 above that). Larger files and
#: workspace archives move in slices of this size.
_TRANSFER_CHUNK_BYTES = 8 * 1024 * 1024
_MIB = 1024 * 1024

#: Short setup and cleanup commands: mkdir, rm, tar of a small workspace.
_FAST_OP_TIMEOUT_S = 30.0
_ARCHIVE_TIMEOUT_S = 300.0

SandboxSize = Literal["nano", "mini", "small", "medium", "large", "big"]


class LizardSandboxClientOptions(BaseSandboxClientOptions):
    """How to create the Lizard sandbox for a run.

    :param template: Sandbox template, ``"base"`` by default.
    :param size: ``"nano"``, ``"mini"``, ``"small"`` (2 vCPU, 4 GB, $0.0162/h),
        ``"medium"``, ``"large"`` or ``"big"``. Unset: the platform default
        (Small on the Pro trial, Medium after the first payment).
    :param timeout: Sandbox lifetime in seconds, 3600 by default. ``0`` means no
        deadline on paid plans; on the Pro trial a sandbox lives 1 hour at most.

    Unknown fields are rejected. The API key is never an option: it stays on
    :class:`LizardSandboxClient`.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["lizard"] = "lizard"
    template: str = Field(default="base", min_length=1)
    size: SandboxSize | None = None
    timeout: int = Field(default=DEFAULT_SANDBOX_TIMEOUT_S, ge=0)


class LizardSandboxSessionState(SandboxSessionState):
    """What a saved run needs to find its sandbox again, or create a like one.

    Holds no credentials.
    """

    type: Literal["lizard"] = "lizard"
    sandbox_id: str
    template: str = "base"
    size: SandboxSize | None = None
    sandbox_timeout: int = DEFAULT_SANDBOX_TIMEOUT_S


def _unsupported(feature: str, *, op: str, detail: str) -> ConfigurationError:
    return ConfigurationError(
        message=f"Lizard sandboxes do not support {feature} through the OpenAI Agents SDK: {detail}",
        error_code=ErrorCode.SANDBOX_CONFIG_INVALID,
        op=op,  # type: ignore[arg-type]
        context={"backend": BACKEND_ID, "feature": feature},
    )


def _reject_unsupported_manifest(manifest: Manifest) -> None:
    if manifest.mount_targets():
        raise _unsupported("mounts", op="start", detail="remove the Mount entries from the manifest")
    if manifest.users or manifest.groups:
        raise _unsupported(
            "manifest users or groups", op="start", detail="commands run as the sandbox's root user"
        )


def _error_context(error: BaseException) -> dict[str, object]:
    context: dict[str, object] = {"backend": BACKEND_ID}
    if isinstance(error, LizardError):
        if error.status_code is not None:
            context["status_code"] = error.status_code
        if error.code:
            context["code"] = error.code
    else:
        context["reason"] = type(error).__name__
    return context


def _retryable(error: BaseException) -> bool | None:
    if isinstance(error, LizardError):
        if error.status_code in TRANSIENT_HTTP_STATUS_CODES or error.status_code == 429:
            return True
        if error.status_code is not None and 400 <= error.status_code < 500:
            return False
        return None
    if isinstance(error, httpx.TransportError):
        return True
    return None


class LizardSandboxSession(BaseSandboxSession):
    """One Lizard sandbox serving one Agents SDK session."""

    state: LizardSandboxSessionState

    def __init__(self, *, state: LizardSandboxSessionState, sandbox: Sandbox) -> None:
        self.state = state
        self._sandbox = sandbox
        self._workspace_root_ready = False
        self._deleted = False

    @property
    def sandbox_id(self) -> str:
        return self.state.sandbox_id

    async def exec(
        self,
        *command: str | Path,
        timeout: float | None = None,
        shell: bool | list[str] = True,
        user: str | User | None = None,
    ) -> ExecResult:
        if user is not None:
            raise _unsupported("running as another user", op="exec", detail="leave run_as unset")
        return await super().exec(*command, timeout=timeout, shell=shell)

    async def _exec_internal(
        self,
        *command: str | Path,
        timeout: float | None = None,
    ) -> ExecResult:
        argv = [str(c) for c in command]
        envs = await self.state.manifest.environment.resolve()
        workdir = self.state.manifest.root if self._workspace_root_ready else None
        limit_s = min(timeout, MAX_EXEC_TIMEOUT_S) if timeout is not None and timeout > 0 else MAX_EXEC_TIMEOUT_S
        try:
            result = await asyncio.to_thread(
                self._sandbox.process.exec_,
                argv,
                envs=envs or None,
                workdir=workdir,
                timeout_ms=max(1, int(limit_s * 1000)),
            )
        except httpx.TimeoutException as e:
            raise ExecTimeoutError(command=command, timeout_s=timeout, cause=e) from e
        except (LizardError, httpx.HTTPError) as e:
            raise ExecTransportError(
                command=command, context=_error_context(e), cause=e, retryable=_retryable(e)
            ) from e
        return ExecResult(
            stdout=result.stdout.encode("utf-8", errors="replace"),
            stderr=result.stderr.encode("utf-8", errors="replace"),
            exit_code=result.exit_code,
        )

    async def _run_checked(self, *command: str, timeout: float, error_path: Path, reason: str) -> None:
        result = await self._exec_internal(*command, timeout=timeout)
        if not result.ok():
            raise WorkspaceArchiveWriteError(
                path=error_path,
                context={
                    "backend": BACKEND_ID,
                    "reason": reason,
                    "exit_code": result.exit_code,
                    "stderr": result.stderr.decode("utf-8", errors="replace")[-2000:],
                },
            )

    async def _prepare_backend_workspace(self) -> None:
        root = self._workspace_root_path()
        self._workspace_root_ready = False
        try:
            result = await self._exec_internal(
                "mkdir", "-p", "--", sandbox_path_str(root), timeout=_FAST_OP_TIMEOUT_S
            )
        except Exception as e:
            raise WorkspaceStartError(path=root, context=_error_context(e), cause=e) from e
        if not result.ok():
            raise WorkspaceStartError(
                path=root,
                context={
                    "backend": BACKEND_ID,
                    "reason": "workspace_root_nonzero_exit",
                    "exit_code": result.exit_code,
                    "stderr": result.stderr.decode("utf-8", errors="replace")[-2000:],
                },
            )
        self._workspace_root_ready = True

    async def read(self, path: Path, *, user: str | User | None = None) -> io.IOBase:
        if user is not None:
            raise _unsupported("running as another user", op="read", detail="leave run_as unset")
        workspace_path = await self._validate_path_access(path)
        try:
            data = await self._download(sandbox_path_str(workspace_path))
        except NotFoundError as e:
            raise WorkspaceReadNotFoundError(path=path, cause=e) from e
        except (LizardError, httpx.HTTPError) as e:
            raise WorkspaceArchiveReadError(
                path=path, context=_error_context(e), cause=e, retryable=_retryable(e)
            ) from e
        return io.BytesIO(data)

    async def write(
        self,
        path: Path,
        data: io.IOBase,
        *,
        user: str | User | None = None,
    ) -> None:
        if user is not None:
            raise _unsupported("running as another user", op="write", detail="leave run_as unset")
        payload = data.read()
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        if not isinstance(payload, (bytes, bytearray)):
            raise WorkspaceWriteTypeError(path=path, actual_type=type(payload).__name__)
        workspace_path = await self._validate_path_access(path, for_write=True)
        try:
            await self._upload(sandbox_path_str(workspace_path), bytes(payload))
        except (LizardError, httpx.HTTPError) as e:
            raise WorkspaceArchiveWriteError(path=workspace_path, context=_error_context(e), cause=e) from e

    async def running(self) -> bool:
        if self._deleted:
            return False
        try:
            info = await asyncio.to_thread(self._sandbox.get_info)
        except Exception:
            return False
        return info.status == "running"

    async def _download(self, path: str) -> bytes:
        """Read a file of any size: one request up to 15 MiB, slices above that."""
        try:
            return await asyncio.to_thread(self._sandbox.fs.read_bytes, path)
        except LizardError as e:
            if e.status_code != 413:
                raise
        size_result = await self._exec_internal("stat", "-c", "%s", "--", path, timeout=_FAST_OP_TIMEOUT_S)
        size_text = size_result.stdout.decode("utf-8", errors="replace").strip()
        if not size_result.ok() or not size_text.isdigit():
            raise LizardError(f"could not read the size of {path}")
        size = int(size_text)
        chunk_mib = max(1, _TRANSFER_CHUNK_BYTES // _MIB)
        part = f"/tmp/openai-agents-part-{uuid.uuid4().hex}"
        data = bytearray()
        try:
            index = 0
            while len(data) < size:
                cut = await self._exec_internal(
                    "dd", f"if={path}", f"of={part}", f"bs={_MIB}",
                    f"skip={index * chunk_mib}", f"count={chunk_mib}",
                    timeout=_ARCHIVE_TIMEOUT_S,
                )
                if not cut.ok():
                    raise LizardError(f"could not slice {path} (dd exit {cut.exit_code})")
                piece = await asyncio.to_thread(self._sandbox.fs.read_bytes, part)
                if not piece:
                    break
                data.extend(piece)
                index += 1
        finally:
            await self._remove_quietly(part)
        if len(data) != size:
            raise LizardError(f"{path} changed while it was read")
        return bytes(data)

    async def _upload(self, path: str, data: bytes) -> None:
        """Write a file of any size: one request up to 8 MiB, slices joined in the sandbox above that."""
        if len(data) <= _TRANSFER_CHUNK_BYTES:
            await asyncio.to_thread(self._sandbox.fs.write, path, data)
            return
        stem = f"/tmp/openai-agents-part-{uuid.uuid4().hex}"
        parts = []
        try:
            for index, offset in enumerate(range(0, len(data), _TRANSFER_CHUNK_BYTES)):
                part = f"{stem}.{index:05d}"
                parts.append(part)
                await asyncio.to_thread(self._sandbox.fs.write, part, data[offset:offset + _TRANSFER_CHUNK_BYTES])
            joined = await self._exec_internal(
                "sh", "-c", 'out=$1; shift; mkdir -p -- "$(dirname -- "$out")" && cat -- "$@" > "$out"',
                "sh", path, *parts,
                timeout=_ARCHIVE_TIMEOUT_S,
            )
            if not joined.ok():
                raise LizardError(f"could not join the parts of {path} (exit {joined.exit_code})")
        finally:
            if parts:
                try:
                    await self._exec_internal("rm", "-f", "--", *parts, timeout=_FAST_OP_TIMEOUT_S)
                except Exception:
                    pass

    def _archive_path(self) -> str:
        return f"/tmp/openai-agents-workspace-{self.state.session_id.hex}.tar"

    def _tar_exclude_args(self) -> list[str]:
        # argv, not a shell string: the patterns need no quoting.
        excludes = []
        for rel in sorted(self._persist_workspace_skip_relpaths(), key=lambda p: p.as_posix()):
            rel_posix = rel.as_posix().lstrip("/")
            if rel_posix and rel_posix not in {".", "/"}:
                excludes.append(f"--exclude=./{rel_posix}")
        return excludes

    async def persist_workspace(self) -> io.IOBase:
        """Archive the workspace root as tar.

        The archive is written to a file in the sandbox and read back as bytes
        (in slices above 15 MiB): command output is capped at 512 KiB per
        stream, so it cannot carry the archive.
        """
        root = self._workspace_root_path()
        error_root = posix_path_for_error(root)
        archive = self._archive_path()
        try:
            result = await self._exec_internal(
                "tar", "-cf", archive, "-C", sandbox_path_str(root), *self._tar_exclude_args(), ".",
                timeout=_ARCHIVE_TIMEOUT_S,
            )
            if not result.ok():
                raise WorkspaceArchiveReadError(
                    path=error_root,
                    context={
                        "backend": BACKEND_ID,
                        "reason": "snapshot_nonzero_exit",
                        "exit_code": result.exit_code,
                        "stderr": result.stderr.decode("utf-8", errors="replace")[-2000:],
                    },
                    retryable=False,
                )
            raw = await self._download(archive)
        except WorkspaceArchiveReadError:
            raise
        except Exception as e:
            raise WorkspaceArchiveReadError(
                path=error_root, context=_error_context(e), cause=e, retryable=_retryable(e)
            ) from e
        finally:
            await self._remove_quietly(archive)
        return io.BytesIO(raw)

    async def hydrate_workspace(self, data: io.IOBase) -> None:
        """Unpack a tar archive from :meth:`persist_workspace` into the workspace root."""
        root = self._workspace_root_path()
        error_root = posix_path_for_error(root)
        raw = data.read()
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if not isinstance(raw, (bytes, bytearray)):
            raise WorkspaceWriteTypeError(path=Path(self._archive_path()), actual_type=type(raw).__name__)
        try:
            validate_tar_bytes(bytes(raw), allow_external_symlink_targets=False)
        except UnsafeTarMemberError as e:
            raise WorkspaceArchiveWriteError(
                path=error_root,
                context={"backend": BACKEND_ID, "reason": "unsafe_or_invalid_tar", "member": e.member},
                cause=e,
            ) from e

        archive = self._archive_path()
        try:
            await self._run_checked(
                "mkdir", "-p", "--", sandbox_path_str(root),
                timeout=_FAST_OP_TIMEOUT_S, error_path=error_root, reason="hydrate_mkdir_failed",
            )
            await self._upload(archive, bytes(raw))
            await self._run_checked(
                "tar", "-xf", archive, "-C", sandbox_path_str(root),
                timeout=_ARCHIVE_TIMEOUT_S, error_path=error_root, reason="hydrate_nonzero_exit",
            )
            self._workspace_root_ready = True
        except WorkspaceArchiveWriteError:
            raise
        except Exception as e:
            raise WorkspaceArchiveWriteError(path=error_root, context=_error_context(e), cause=e) from e
        finally:
            await self._remove_quietly(archive)

    async def _remove_quietly(self, path: str) -> None:
        try:
            await self._exec_internal("rm", "-f", "--", path, timeout=_FAST_OP_TIMEOUT_S)
        except Exception:
            pass

    async def _delete_sandbox(self) -> None:
        """Delete the Lizard sandbox. Safe to call more than once."""
        if self._deleted:
            return
        await asyncio.to_thread(self._sandbox.kill)
        self._deleted = True

    async def _shutdown_backend(self) -> None:
        try:
            await self._delete_sandbox()
        except Exception as e:
            logger.warning(
                "Failed to delete Lizard sandbox %s on shutdown: %s", self.state.sandbox_id, type(e).__name__
            )


class LizardSandboxClient(BaseSandboxClient[LizardSandboxClientOptions]):
    """Creates, resumes and deletes Lizard sandboxes for the OpenAI Agents SDK.

    :param project: The project the sandboxes belong to (ID, slug or name).
        Defaults to the ``LIZARD_PROJECT`` environment variable.
    :param api_key: A Lizard API key. Defaults to ``LIZARD_API_KEY``. It stays
        on this client: options and saved session state never hold it.
    :param api_url: Defaults to ``LIZARD_API_URL`` or https://lizard.build.
    """

    backend_id = BACKEND_ID
    _instrumentation: Instrumentation

    def __init__(
        self,
        *,
        project: str | None = None,
        api_key: str | None = None,
        api_url: str | None = None,
        instrumentation: Instrumentation | None = None,
        dependencies: Dependencies | None = None,
    ) -> None:
        self._config = ConnectionConfig(api_key=api_key, api_url=api_url)
        self._project = project or os.environ.get("LIZARD_PROJECT") or None
        self._project_id: str | None = None
        self._instrumentation = instrumentation if instrumentation is not None else Instrumentation()
        self._dependencies = dependencies

    def __repr__(self) -> str:
        return f"LizardSandboxClient(project={self._project!r}, api_url={self._config.api_url!r})"

    def _resolve_project_id(self) -> str:
        if self._project_id is None:
            if not self._project:
                raise LizardError(
                    "A project is required to create a sandbox. Pass "
                    'LizardSandboxClient(project="my-project") or set LIZARD_PROJECT.'
                )
            self._project_id = resolve_project_id(self._project, self._config)
        return self._project_id

    def _create_sandbox(self, *, template: str, size: SandboxSize | None, timeout_s: int) -> Sandbox:
        return Sandbox.create(
            template,
            size=size,
            project_id=self._resolve_project_id(),
            api_key=self._config.api_key,
            api_url=self._config.api_url,
            timeout_ms=timeout_s * 1000,
        )

    async def _create_sandbox_async(
        self, *, template: str, size: SandboxSize | None, timeout_s: int, root: str
    ) -> Sandbox:
        try:
            return await asyncio.to_thread(
                self._create_sandbox, template=template, size=size, timeout_s=timeout_s
            )
        except (LizardError, httpx.HTTPError) as e:
            context = _error_context(e)
            # The platform's own sentence, e.g. why a size is not on the trial. It carries no key.
            context["detail"] = str(e)[:500]
            raise WorkspaceStartError(path=Path(root), context=context, cause=e) from e

    async def create(
        self,
        *,
        snapshot: SnapshotSpec | SnapshotBase | None = None,
        manifest: Manifest | None = None,
        options: LizardSandboxClientOptions,
    ) -> SandboxSession:
        if not isinstance(options, LizardSandboxClientOptions):
            raise TypeError("LizardSandboxClient requires a LizardSandboxClientOptions instance")
        manifest = manifest if manifest is not None else Manifest()
        self._validate_manifest_for_create(manifest)
        _reject_unsupported_manifest(manifest)

        sandbox = await self._create_sandbox_async(
            template=options.template, size=options.size, timeout_s=options.timeout, root=manifest.root
        )
        try:
            session_id = uuid.uuid4()
            state = LizardSandboxSessionState(
                session_id=session_id,
                manifest=manifest,
                snapshot=resolve_snapshot(snapshot, str(session_id)),
                sandbox_id=sandbox.sandbox_id,
                template=options.template,
                size=options.size,
                sandbox_timeout=options.timeout,
            )
            inner = LizardSandboxSession(state=state, sandbox=sandbox)
            return self._wrap_session(inner, instrumentation=self._instrumentation)
        except BaseException:
            try:
                await asyncio.to_thread(sandbox.kill)
            except Exception:
                pass
            raise

    async def delete(self, session: SandboxSession) -> SandboxSession:
        inner = session._inner
        if not isinstance(inner, LizardSandboxSession):
            raise TypeError("LizardSandboxClient.delete expects a LizardSandboxSession")
        await inner._delete_sandbox()
        return session

    def _reconnect(self, sandbox_id: str) -> Sandbox | None:
        """The saved sandbox, running again if it was paused; None if it is gone."""
        try:
            sandbox = Sandbox.connect(sandbox_id, api_key=self._config.api_key, api_url=self._config.api_url)
            info = sandbox.get_info()
            if info.status == "pausing":
                # A pause still finishing (seconds after pause()): wait for it, then resume below.
                # Treating it as gone would start an empty sandbox and leave this one paused.
                try:
                    info = sandbox.wait_for_status("paused", wait_timeout_ms=120_000)
                except ConflictError:
                    # The pause failed (back to running, with pause_error) or the sandbox stopped.
                    info = sandbox.get_info()
            if info.status == "paused":
                # A resume boots the sandbox fresh with its saved files; processes do not survive.
                sandbox.resume()
                info = sandbox.wait_for_status("running", wait_timeout_ms=120_000)
            elif info.status == "resuming":
                info = sandbox.wait_for_status("running", wait_timeout_ms=120_000)
            # stopping, stopped and crashed cannot run again.
            return sandbox if info.status == "running" else None
        except NotFoundError:
            return None

    async def resume(self, state: SandboxSessionState) -> SandboxSession:
        if not isinstance(state, LizardSandboxSessionState):
            raise TypeError("LizardSandboxClient.resume expects a LizardSandboxSessionState")
        state.assert_path_grants_rebound()
        _reject_unsupported_manifest(state.manifest)

        sandbox = await asyncio.to_thread(self._reconnect, state.sandbox_id)
        reconnected = sandbox is not None
        if sandbox is None:
            # The sandbox ended (deleted or past its lifetime): start a like one. The runner
            # then restores the workspace from the saved snapshot, if the run kept one.
            sandbox = await self._create_sandbox_async(
                template=state.template,
                size=state.size,
                timeout_s=state.sandbox_timeout,
                root=state.manifest.root,
            )
            state.sandbox_id = sandbox.sandbox_id
            state.workspace_root_ready = False

        inner = LizardSandboxSession(state=state, sandbox=sandbox)
        inner._set_start_state_preserved(reconnected, system=reconnected)
        return self._wrap_session(inner, instrumentation=self._instrumentation)

    def deserialize_session_state(self, payload: dict[str, object]) -> SandboxSessionState:
        return self._deserialize_session_state_payload(payload, LizardSandboxSessionState)
