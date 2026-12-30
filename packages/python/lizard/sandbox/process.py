from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Sequence, TYPE_CHECKING

from ..config import HTTP_TIMEOUT_S
from ..config import path_segment as _q

if TYPE_CHECKING:
    from ..config import ConnectionConfig

#: The platform's own exec timeout when the request names none.
_SERVER_EXEC_TIMEOUT_MS = 150_000
#: Extra time the client waits beyond the command's timeout. The platform answers when the
#: command ends or hits its timeout, so giving up at exactly that moment raced its answer
#: (it sends a keepalive only every 10 s).
_EXEC_TIMEOUT_SLACK_S = 15


@dataclass
class ProcessResult:
    """Result of a process executed inside a Lizard sandbox."""

    stdout: str
    stderr: str
    exit_code: int
    #: True when the platform cut the output off at its limit (512 KiB, stdout and stderr together).
    truncated: bool = False


@dataclass
class ProcessInfo:
    """A process the sandbox is currently running (one started through ``exec_``)."""

    pid: int
    #: The argv: ``["/bin/sh", "-c", "npm test"]`` for a shell command.
    cmd: list[str]
    #: When the process started, unix milliseconds; 0 when the sandbox does not report it.
    started_at: int = 0
    #: ``cmd`` joined with spaces, for display.
    command: str | None = None
    #: Working directory the process was started in, when known.
    cwd: str | None = None
    #: The process's tag, when it was started with one.
    tag: str | None = None


class Process:
    """
    Run processes inside a Lizard sandbox.

    Access via ``sandbox.process``.
    """

    def __init__(self, sandbox_id: str, config: "ConnectionConfig"):
        self._sandbox_id = sandbox_id
        self._config = config

    def exec_(
        self,
        cmd: "str | Sequence[str]",
        *,
        envs: dict[str, str] | None = None,
        user: str | None = None,
        workdir: str | None = None,
        timeout_ms: int | None = None,
        on_stdout: "Callable[[str], None] | None" = None,
        on_stderr: "Callable[[str], None] | None" = None,
        on_pid: "Callable[[int], None] | None" = None,
    ) -> ProcessResult:
        """
        Execute a command inside the sandbox and wait for it to finish.

        The command runs in a shell inside the Lizard sandbox and returns
        stdout, stderr, and the exit code when it completes.

        :param cmd: Shell command to run inside the sandbox, or an argv list that is
            executed directly with no shell -- nothing in it is interpreted, so it
            is the safe way to pass untrusted text as an argument.
        :param envs: Additional environment variables for this execution.
        :param user: Run as this Linux user (default: ``root``).
        :param workdir: Working directory inside the sandbox.
        :param timeout_ms: Execution timeout in milliseconds, 150,000 by default. A
            command that reaches it is stopped and returns exit code -1 with
            ``Exec outcome unknown`` in stderr.
        :param on_stdout: Called with each stdout line as it is produced, rather
            than at the end. Passing it switches the call to a streaming read.
        :param on_stderr: Called with each stderr line as it is produced.
        :param on_pid: Called once with the process's pid before any output, so a
            streaming call has something to pass to :meth:`kill`.

        Example::

            result = sandbox.process.exec_("node index.js")
            print(result.stdout)

        Example passing untrusted text as an argument, not through a shell::

            sandbox.process.exec_(["grep", "-rn", "--", user_query, "/workspace"])

        Example with options::

            result = sandbox.process.exec_(
                "npm test",
                workdir="/app",
                envs={"NODE_ENV": "test"},
            )
        """
        import httpx

        body: dict = {"cmd": cmd if isinstance(cmd, str) else [str(a) for a in cmd]}
        if envs:
            body["envs"] = envs
        if user:
            body["user"] = user
        if workdir:
            body["workdir"] = workdir
        if timeout_ms:
            body["timeoutMs"] = timeout_ms
        if on_pid is not None:
            # The pid event is opt-in: older CLIs print any unknown data line as output.
            body["pidEvent"] = True

        timeout = (timeout_ms or _SERVER_EXEC_TIMEOUT_MS) / 1000 + _EXEC_TIMEOUT_SLACK_S

        if on_stdout is not None or on_stderr is not None or on_pid is not None:
            return self._exec_streaming(body, timeout, on_stdout, on_stderr, on_pid)

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self._sandbox_id)}/exec",
            headers=self._config.headers,
            json=body,
            timeout=timeout,
        )

        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)

        data = res.json()
        return ProcessResult(
            stdout=data.get("stdout", ""),
            stderr=data.get("stderr", ""),
            exit_code=data.get("exitCode", 0),
            truncated=bool(data.get("truncated", False)),
        )

    def _exec_streaming(
        self,
        body: dict,
        timeout: float,
        on_stdout: "Callable[[str], None] | None",
        on_stderr: "Callable[[str], None] | None",
        on_pid: "Callable[[int], None] | None" = None,
    ) -> ProcessResult:
        """Read the exec output as an SSE stream, handing each line to the caller as
        it arrives while still accumulating the full result.

        The platform has always streamed exec output; it just has to be asked for it
        with an SSE Accept header. Events are ``{"pid"}`` first (when asked for with
        ``pidEvent``), ``{"stream", "line"}`` for output and ``{"exitCode"}`` at the end.
        """
        import httpx
        import json as _json

        headers = dict(self._config.headers)
        headers["Accept"] = "text/event-stream"

        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        exit_code: int | None = None
        truncated = False

        with httpx.stream(
            "POST",
            f"{self._config.api_url}/api/sandboxes/{_q(self._sandbox_id)}/exec",
            headers=headers,
            json=body,
            timeout=timeout,
        ) as res:
            if not res.is_success:
                res.read()
                from ..errors import handle_api_error
                handle_api_error(res.status_code, res.text)
            for raw in res.iter_lines():
                if not raw.startswith("data:"):
                    continue
                try:
                    ev = _json.loads(raw[5:].strip())
                except ValueError:
                    continue  # a partial or non-JSON keepalive frame
                line = ev.get("line")
                if line is not None:
                    if ev.get("stream") == "stderr":
                        stderr_parts.append(line)
                        if on_stderr is not None:
                            on_stderr(line)
                    else:
                        stdout_parts.append(line)
                        if on_stdout is not None:
                            on_stdout(line)
                if ev.get("pid") is not None and on_pid is not None:
                    on_pid(ev["pid"])
                if ev.get("exitCode") is not None:
                    exit_code = ev["exitCode"]
                if ev.get("truncated"):
                    truncated = True

        if exit_code is None:
            # The platform always ends the stream with the exit event; a stream that ends
            # without one did not finish, and reporting exit code 0 would claim it succeeded.
            from ..errors import LizardError
            err = LizardError("Exec stream ended without exit status")
            err.code = "EXEC_STREAM_INCOMPLETE"
            raise err

        return ProcessResult(
            stdout="\n".join(stdout_parts),
            stderr="\n".join(stderr_parts),
            exit_code=exit_code,
            truncated=truncated,
        )

    def list(self) -> list[ProcessInfo]:
        """List the processes this sandbox is currently running.

        Only processes started through :meth:`exec_` -- not every process in the
        guest. Those are the ones you can act on; the rest are the image's own
        business.
        """
        import httpx

        res = httpx.get(
            f"{self._config.api_url}/api/sandboxes/{_q(self._sandbox_id)}/processes",
            headers=self._config.headers,
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)
        out = []
        for p in res.json():
            cmd = p.get("cmd") or []
            if isinstance(cmd, str):
                cmd = cmd.split()
            out.append(ProcessInfo(
                pid=p["pid"],
                cmd=list(cmd),
                started_at=p.get("startedAt") or 0,
                command=p.get("command") or " ".join(cmd),
                cwd=p.get("cwd"),
                tag=p.get("tag"),
            ))
        return out

    def kill(self, pid: int, signal: str = "SIGTERM") -> None:
        """Signal a running process. Defaults to ``SIGTERM``.

        The signal goes to the whole process tree, so a shell's children die with it --
        killing ``sh -c 'sleep 100'`` otherwise leaves the sleep running.

        The pid comes from :meth:`list`, or from ``on_pid`` during a streaming
        :meth:`exec_`.
        """
        import httpx

        res = httpx.post(
            f"{self._config.api_url}/api/sandboxes/{_q(self._sandbox_id)}/processes/signal",
            headers=self._config.headers,
            json={"pid": pid, "signal": signal},
            timeout=HTTP_TIMEOUT_S,
        )
        if not res.is_success:
            from ..errors import handle_api_error
            handle_api_error(res.status_code, res.text)
