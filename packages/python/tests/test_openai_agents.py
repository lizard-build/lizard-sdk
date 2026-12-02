"""The OpenAI Agents SDK provider against a fake Lizard platform. No network.

The fake stands in for the Lizard HTTP API at the transport the SDK uses
(module-level httpx calls), so these tests run the real request code.
"""
import asyncio
import io
import json
import subprocess
import sys
import tarfile
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import httpx
import pytest

pytest.importorskip("agents.sandbox")

from agents import RunConfig, Runner  # noqa: E402
from agents.sandbox import Manifest, SandboxAgent, SandboxRunConfig  # noqa: E402
from agents.sandbox.capabilities import Shell  # noqa: E402
from agents.sandbox.entries import File, S3Mount  # noqa: E402
from agents.sandbox.entries.mounts.base import InContainerMountStrategy  # noqa: E402
from agents.sandbox.entries.mounts.patterns import MountpointMountPattern  # noqa: E402
from agents.sandbox.errors import (  # noqa: E402
    ConfigurationError,
    ExecTimeoutError,
    ExecTransportError,
    ExposedPortUnavailableError,
    WorkspaceArchiveWriteError,
    WorkspaceReadNotFoundError,
    WorkspaceStartError,
)
from agents.sandbox.manifest import User  # noqa: E402
from agents.sandbox.session import BaseSandboxClientOptions  # noqa: E402
from agents.testing import ScriptedModel, assistant_message, function_call  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from lizard.openai_agents import (  # noqa: E402
    LizardSandboxClient,
    LizardSandboxClientOptions,
    LizardSandboxSessionState,
)

API_KEY = "liz_test_secret_key"
API_URL = "https://test.invalid"


class FakePlatform:
    """In-memory Lizard sandboxes: create, info, delete, pause/resume, exec, files."""

    def __init__(self):
        self.sandboxes: dict[str, dict] = {}
        self.calls: list[tuple[str, str, object]] = []
        self.creates: list[dict] = []
        self.create_error: tuple[int, dict] | None = None
        self.exec_error: tuple[int, dict] | None = None
        self.shell = lambda cmd: (f"ran: {cmd}\n", "", 0)
        self.read_limit = 15 * 1024 * 1024

    # -- routing ---------------------------------------------------------
    def handle(self, method: str, url: str, **kw) -> httpx.Response:
        assert kw["headers"]["X-API-Key"] == API_KEY
        path = urlsplit(url).path
        body = kw.get("json")
        self.calls.append((method, path, body))
        parts = path.strip("/").split("/")
        if path == "/api/projects":
            return httpx.Response(200, json=[{"id": "proj_1", "slug": "agents", "name": "Agents"}])
        if path == "/api/sandboxes" and method == "POST":
            return self.create(body)
        sid = parts[2]
        sb = self.sandboxes.get(sid)
        if sb is None or sb["status"] == "deleted":
            return httpx.Response(404, json={"error": "Sandbox not found"})
        rest = parts[3:]
        if not rest:
            if method == "DELETE":
                sb["status"] = "deleted"
                return httpx.Response(200, json={"ok": True})
            info = {"sandboxId": sid, "status": sb["status"], "size": sb["size"], "pauseError": sb.get("pause_error")}
            if sb.get("next_statuses"):
                # A status in transition: each read after this one sees the next status.
                nxt = sb["next_statuses"].pop(0)
                sb.update(nxt if isinstance(nxt, dict) else {"status": nxt})
            return httpx.Response(200, json=info)
        if rest == ["resume"]:
            if sb["status"] == "pausing":
                return httpx.Response(409, json={"error": "Wait for the sandbox to finish pausing"})
            sb["status"] = "running"
            return httpx.Response(200, json={"ok": True})
        if rest == ["exec"]:
            return self.exec(sb, body)
        if rest == ["files"] and method == "POST":
            data = body["content"]
            import base64
            raw = base64.b64decode(data) if body.get("encoding") == "base64" else data.encode()
            sb["files"][body["path"]] = raw
            return httpx.Response(200, json={"ok": True})
        if rest == ["files"] and method == "GET":
            p = kw["params"]["path"]
            if p not in sb["files"]:
                return httpx.Response(404, json={"error": f"path '{p}' does not exist"})
            if len(sb["files"][p]) > self.read_limit:
                return httpx.Response(413, json={"error": "File is larger than the limit"})
            return httpx.Response(200, content=sb["files"][p])
        raise AssertionError(f"unexpected call {method} {path}")

    def create(self, body):
        self.creates.append(body)
        if self.create_error:
            status, payload = self.create_error
            return httpx.Response(status, json=payload)
        sid = f"sb-{len(self.creates)}"
        self.sandboxes[sid] = {"status": "running", "size": body.get("size"), "files": {}, "dirs": {"/", "/tmp"}, "execs": []}
        return httpx.Response(200, json={"sandboxId": sid})

    # -- exec ------------------------------------------------------------
    def exec(self, sb, body):
        if self.exec_error:
            status, payload = self.exec_error
            return httpx.Response(status, json=payload)
        argv = body["cmd"]
        sb["execs"].append(body)
        out, err, code = "", "", 0
        if argv[:2] == ["mkdir", "-p"]:
            sb["dirs"].add(argv[-1])
        elif argv[:2] == ["rm", "-f"]:
            for p in argv[3:]:
                sb["files"].pop(p, None)
        elif argv[:3] == ["stat", "-c", "%s"]:
            out = f"{len(sb['files'][argv[-1]])}\n"
        elif argv[0] == "dd":
            kv = dict(a.split("=", 1) for a in argv[1:])
            bs, skip, count = int(kv["bs"]), int(kv["skip"]), int(kv["count"])
            sb["files"][kv["of"]] = sb["files"][kv["if"]][skip * bs:(skip + count) * bs]
        elif argv[:2] == ["sh", "-c"] and argv[2].startswith("out=$1; shift;"):
            out_path, parts = argv[4], argv[5:]
            sb["files"][out_path] = b"".join(sb["files"][p] for p in parts)
        elif argv[0] in ("chmod", "chown"):
            pass
        elif argv[:2] == ["test", "-d"]:
            code = 0 if argv[-1] in sb["dirs"] else 1
        elif argv[:2] == ["tar", "-cf"]:
            archive, root = argv[2], argv[4]
            excludes = [a.split("=", 1)[1][2:] for a in argv[5:-1]]
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                for p, data in sorted(sb["files"].items()):
                    if not p.startswith(root.rstrip("/") + "/"):
                        continue
                    rel = p[len(root.rstrip("/")) + 1:]
                    if any(rel == e or rel.startswith(e + "/") for e in excludes):
                        continue
                    info = tarfile.TarInfo("./" + rel)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            sb["files"][archive] = buf.getvalue()
        elif argv[:2] == ["tar", "-xf"]:
            archive, root = argv[2], argv[4]
            with tarfile.open(fileobj=io.BytesIO(sb["files"][archive])) as tar:
                for m in tar.getmembers():
                    if m.isfile():
                        rel = str(PurePosixPath(m.name))
                        sb["files"][root.rstrip("/") + "/" + rel] = tar.extractfile(m).read()
        elif argv[:2] in (["sh", "-lc"], ["sh", "-c"]):
            if argv[2] == "sleep 99":
                raise httpx.ReadTimeout("timed out")
            out, err, code = self.shell(argv[2])
        else:
            out, err, code = "", f"{argv[0]}: not found", 127
        return httpx.Response(200, json={"stdout": out, "stderr": err, "exitCode": code})


@pytest.fixture
def platform(monkeypatch):
    fake = FakePlatform()
    monkeypatch.setattr(httpx, "post", lambda url, **kw: fake.handle("POST", url, **kw))
    monkeypatch.setattr(httpx, "get", lambda url, **kw: fake.handle("GET", url, **kw))
    monkeypatch.setattr(httpx, "delete", lambda url, **kw: fake.handle("DELETE", url, **kw))
    monkeypatch.setenv("LIZARD_API_URL", API_URL)
    monkeypatch.delenv("LIZARD_PROJECT", raising=False)
    return fake


def client(**kw) -> LizardSandboxClient:
    return LizardSandboxClient(api_key=API_KEY, project=kw.pop("project", "agents"), **kw)


def run(coro):
    return asyncio.run(coro)


# -- options -----------------------------------------------------------------

def test_options_defaults_and_parse():
    o = LizardSandboxClientOptions()
    assert (o.type, o.template, o.size, o.timeout) == ("lizard", "base", None, 3600)
    parsed = BaseSandboxClientOptions.parse({"type": "lizard", "template": "claude", "size": "small"})
    assert isinstance(parsed, LizardSandboxClientOptions)
    assert (parsed.template, parsed.size) == ("claude", "small")
    assert o.model_dump() == {"type": "lizard", "template": "base", "size": None, "timeout": 3600}


@pytest.mark.parametrize("bad", [
    {"exposed_ports": [8080]},
    {"api_key": "liz_x"},
    {"size": "huge"},
    {"timeout": -1},
    {"template": ""},
])
def test_options_reject_unknown_and_invalid_fields(bad):
    with pytest.raises(ValidationError):
        LizardSandboxClientOptions(**bad)


# -- create, exec, files ------------------------------------------------------

def test_create_sends_template_size_lifetime_and_project(platform):
    session = run(client().create(options=LizardSandboxClientOptions(template="base", size="small", timeout=600)))
    assert platform.creates == [{
        "template": "base", "timeoutMs": 600_000, "projectId": "proj_1", "size": "small", "region": "us-east-1",
    }]
    assert session._inner.state.sandbox_id == "sb-1"


def test_project_comes_from_env(platform, monkeypatch):
    monkeypatch.setenv("LIZARD_PROJECT", "agents")
    run(LizardSandboxClient(api_key=API_KEY).create(options=LizardSandboxClientOptions()))
    assert platform.creates[0]["projectId"] == "proj_1"


def test_no_project_is_an_error_before_any_create(platform):
    with pytest.raises(WorkspaceStartError) as e:
        run(LizardSandboxClient(api_key=API_KEY).create(options=LizardSandboxClientOptions()))
    assert "LIZARD_PROJECT" in str(e.value.cause)
    assert platform.creates == []


def test_create_failure_keeps_the_platform_code(platform):
    platform.create_error = (403, {"error": "Medium sandboxes start after the first payment", "code": "TRIAL_SANDBOX_SIZE"})
    with pytest.raises(WorkspaceStartError) as e:
        run(client().create(options=LizardSandboxClientOptions(size="medium")))
    assert e.value.context["code"] == "TRIAL_SANDBOX_SIZE"
    assert e.value.context["status_code"] == 403
    assert API_KEY not in json.dumps(e.value.context)


def test_exec_runs_in_workspace_root_with_manifest_env(platform):
    async def go():
        manifest = Manifest(root="/work", environment={"value": {"GREETING": "hi"}})
        session = await client().create(manifest=manifest, options=LizardSandboxClientOptions())
        async with session:
            result = await session.exec("echo $GREETING")
        return result

    result = run(go())
    assert result.ok() and result.stdout == b"ran: echo $GREETING\n"
    execs = platform.sandboxes["sb-1"]["execs"]
    assert execs[0]["cmd"] == ["mkdir", "-p", "--", "/work"]
    last = execs[-1]
    assert last["cmd"] == ["sh", "-lc", "echo $GREETING"]
    assert last["workdir"] == "/work"
    assert last["envs"] == {"GREETING": "hi"}
    # The runner-owned cleanup deleted the sandbox.
    assert platform.sandboxes["sb-1"]["status"] == "deleted"


def test_nonzero_exit_is_a_result_not_an_error(platform):
    platform.shell = lambda cmd: ("", "boom", 3)

    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            return await session.exec("false")

    result = run(go())
    assert (result.exit_code, result.stderr) == (3, b"boom")


def test_files_round_trip_binary_and_missing_file(platform):
    payload = bytes(range(256))

    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            await session.write("data/blob.bin", io.BytesIO(payload))
            back = (await session.read("data/blob.bin")).read()
            with pytest.raises(WorkspaceReadNotFoundError):
                await session.read("missing.txt")
            return back

    assert run(go()) == payload
    assert "/workspace/data/blob.bin" in platform.sandboxes["sb-1"]["files"]


def test_manifest_files_are_materialized(platform):
    async def go():
        manifest = Manifest(entries={"README.md": File(content=b"# hello\n")})
        async with await client().create(manifest=manifest, options=LizardSandboxClientOptions()):
            pass

    run(go())
    assert platform.sandboxes["sb-1"]["files"]["/workspace/README.md"] == b"# hello\n"


def test_command_timeouts_are_capped_at_the_platform_limit(platform):
    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            await session.exec("echo a")
            await session.exec("echo b", timeout=3600)
            await session.exec("echo c", timeout=2.5)

    run(go())
    sent = {b["cmd"][-1]: b["timeoutMs"] for b in platform.sandboxes["sb-1"]["execs"] if b["cmd"][0] == "sh"}
    assert sent == {"echo a": 600_000, "echo b": 600_000, "echo c": 2_500}


def test_large_files_move_in_slices(platform, monkeypatch):
    import lizard.openai_agents.sandbox as provider

    monkeypatch.setattr(provider, "_TRANSFER_CHUNK_BYTES", 1024 * 1024)
    platform.read_limit = 1024 * 1024
    blob = bytes(range(256)) * (4096 * 3 + 7)  # just over 3 MiB

    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            await session.write("big/blob.bin", io.BytesIO(blob))
            back = (await session.read("big/blob.bin")).read()
            archive = (await session.persist_workspace()).read()
            return back, archive

    back, archive = run(go())
    assert back == blob
    member = tarfile.open(fileobj=io.BytesIO(archive)).extractfile("./big/blob.bin").read()
    assert member == blob
    files = platform.sandboxes["sb-1"]["files"]
    assert not any(p.startswith("/tmp/openai-agents-") for p in files)
    writes = [c for c in platform.calls if c[0] == "POST" and c[1].endswith("/files")]
    assert len(writes) == 4  # four 1 MiB slices, none over the limit


def test_exec_timeout_and_transport_errors(platform):
    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            with pytest.raises(ExecTimeoutError):
                await session.exec("sleep 99", timeout=1)
            platform.exec_error = (503, {"error": "node unavailable"})
            with pytest.raises(ExecTransportError) as e:
                await session.exec("echo hi")
            platform.exec_error = None
            return e.value

    err = run(go())
    assert err.retryable is True
    assert err.context["status_code"] == 503


# -- workspace persistence ------------------------------------------------------

def test_persist_and_hydrate_round_trip_through_tar(platform):
    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as first:
            inner = first._inner
            await first.write("src/app.py", io.BytesIO(b"print('ok')\n"))
            await first.write("notes.txt", io.BytesIO(b"keep\n"))
            inner.register_persist_workspace_skip_path("cache")
            await first.write("cache/big.bin", io.BytesIO(b"x" * 10))
            archive = (await first.persist_workspace()).read()
        async with await client().create(options=LizardSandboxClientOptions()) as second:
            await second.hydrate_workspace(io.BytesIO(archive))
            files = dict(platform.sandboxes["sb-2"]["files"])
        return archive, files

    archive, files = run(go())
    names = tarfile.open(fileobj=io.BytesIO(archive)).getnames()
    assert sorted(names) == ["./notes.txt", "./src/app.py"]
    assert files["/workspace/src/app.py"] == b"print('ok')\n"
    assert "/workspace/cache/big.bin" not in files
    # The temporary archive was removed from both sandboxes.
    assert not any(p.startswith("/tmp/openai-agents-workspace-") for p in files)


def test_hydrate_rejects_an_unsafe_archive(platform):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))

    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            with pytest.raises(WorkspaceArchiveWriteError):
                await session.hydrate_workspace(io.BytesIO(buf.getvalue()))

    run(go())
    assert not any("escape" in p for p in platform.sandboxes["sb-1"]["files"])


# -- what is refused --------------------------------------------------------------

def test_mounts_are_refused_before_a_sandbox_is_created(platform):
    manifest = Manifest(entries={"data": S3Mount(bucket="b", mount_strategy=InContainerMountStrategy(pattern=MountpointMountPattern()))})
    with pytest.raises(ConfigurationError, match="mounts"):
        run(client().create(manifest=manifest, options=LizardSandboxClientOptions()))
    assert platform.creates == []


def test_manifest_users_are_refused_before_a_sandbox_is_created(platform):
    with pytest.raises(ConfigurationError, match="users"):
        run(client().create(manifest=Manifest(users=[User(name="dev")]), options=LizardSandboxClientOptions()))
    assert platform.creates == []


def test_other_users_pty_and_ports_are_refused(platform):
    async def go():
        async with await client().create(options=LizardSandboxClientOptions()) as session:
            with pytest.raises(ConfigurationError):
                await session.exec("id", user="dev")
            with pytest.raises(ConfigurationError):
                await session.read("x", user="dev")
            with pytest.raises(ConfigurationError):
                await session.write("x", io.BytesIO(b""), user="dev")
            assert session.supports_pty() is False
            with pytest.raises(NotImplementedError):
                await session.pty_exec_start("bash")
            with pytest.raises(ExposedPortUnavailableError):
                await session.resolve_exposed_port(3000)
            return [b["cmd"] for b in platform.sandboxes["sb-1"]["execs"]]

    cmds = run(go())
    assert all(c[0] != "sudo" and "id" not in c for c in cmds)


def test_dict_options_for_another_backend_are_refused(platform):
    with pytest.raises(TypeError):
        run(client().create(options={"type": "lizard"}))


# -- state, resume, delete ---------------------------------------------------------

def test_state_round_trip_holds_no_credentials(platform):
    c = client()

    async def go():
        session = await c.create(options=LizardSandboxClientOptions(size="small"))
        payload = c.serialize_session_state(session._inner.state)
        await c.delete(session)
        return payload

    payload = run(go())
    text = json.dumps(payload)
    assert API_KEY not in text and "api_key" not in text
    assert payload["type"] == "lizard" and payload["sandbox_id"] == "sb-1" and payload["size"] == "small"
    state = c.deserialize_session_state(json.loads(text))
    assert isinstance(state, LizardSandboxSessionState)
    assert state.sandbox_id == "sb-1"


def test_resume_reattaches_to_a_running_sandbox(platform):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions())
        state = c.deserialize_session_state(c.serialize_session_state(first._inner.state))
        second = await c.resume(state)
        return second

    second = run(go())
    assert len(platform.creates) == 1
    assert second._inner.state.sandbox_id == "sb-1"
    assert second._inner._workspace_state_preserved_on_start() is True


def test_resume_wakes_a_paused_sandbox(platform):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions())
        platform.sandboxes["sb-1"]["status"] = "paused"
        return await c.resume(c.deserialize_session_state(c.serialize_session_state(first._inner.state)))

    second = run(go())
    assert ("POST", "/api/sandboxes/sb-1/resume", None) in platform.calls
    assert second._inner.state.sandbox_id == "sb-1" and len(platform.creates) == 1


@pytest.fixture
def no_poll_sleep(monkeypatch):
    import lizard.sandbox.sandbox as sandbox_module
    monkeypatch.setattr(sandbox_module.time, "sleep", lambda _s: None)


def test_resume_waits_for_a_pausing_sandbox_and_keeps_it(platform, no_poll_sleep):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions())
        platform.sandboxes["sb-1"]["files"]["/workspace/notes.txt"] = b"still here"
        # Right after pause() the sandbox reads "pausing" for a few seconds, then "paused".
        platform.sandboxes["sb-1"]["status"] = "pausing"
        platform.sandboxes["sb-1"]["next_statuses"] = ["pausing", "pausing", "pausing", "paused"]
        return await c.resume(c.deserialize_session_state(c.serialize_session_state(first._inner.state)))

    second = run(go())
    assert len(platform.creates) == 1
    assert second._inner.state.sandbox_id == "sb-1"
    assert second._inner._workspace_state_preserved_on_start() is True
    assert ("POST", "/api/sandboxes/sb-1/resume", None) in platform.calls
    assert platform.sandboxes["sb-1"]["status"] == "running"
    assert platform.sandboxes["sb-1"]["files"]["/workspace/notes.txt"] == b"still here"


def test_resume_keeps_a_sandbox_whose_pause_failed(platform, no_poll_sleep):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions())
        platform.sandboxes["sb-1"]["status"] = "pausing"
        platform.sandboxes["sb-1"]["next_statuses"] = [
            "pausing", "pausing", {"status": "running", "pause_error": "Pause failed"},
        ]
        return await c.resume(c.deserialize_session_state(c.serialize_session_state(first._inner.state)))

    second = run(go())
    assert len(platform.creates) == 1 and second._inner.state.sandbox_id == "sb-1"
    assert ("POST", "/api/sandboxes/sb-1/resume", None) not in platform.calls


def test_resume_waits_for_a_resuming_sandbox(platform, no_poll_sleep):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions())
        platform.sandboxes["sb-1"]["status"] = "resuming"
        platform.sandboxes["sb-1"]["next_statuses"] = ["resuming", "resuming", "resuming", "running"]
        return await c.resume(c.deserialize_session_state(c.serialize_session_state(first._inner.state)))

    second = run(go())
    assert len(platform.creates) == 1 and second._inner.state.sandbox_id == "sb-1"
    assert ("POST", "/api/sandboxes/sb-1/resume", None) not in platform.calls


@pytest.mark.parametrize("status", ["stopping", "stopped", "crashed"])
def test_resume_replaces_a_sandbox_that_cannot_run_again(platform, status):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions())
        platform.sandboxes["sb-1"]["status"] = status
        return await c.resume(c.deserialize_session_state(c.serialize_session_state(first._inner.state)))

    second = run(go())
    assert second._inner.state.sandbox_id == "sb-2" and len(platform.creates) == 2


def test_resume_replaces_a_sandbox_that_is_gone(platform):
    c = client()

    async def go():
        first = await c.create(options=LizardSandboxClientOptions(template="claude", size="small", timeout=900))
        payload = c.serialize_session_state(first._inner.state)
        await c.delete(first)
        return await c.resume(c.deserialize_session_state(payload))

    second = run(go())
    assert second._inner.state.sandbox_id == "sb-2"
    assert second._inner.state.workspace_root_ready is False
    assert platform.creates[1]["template"] == "claude"
    assert platform.creates[1]["size"] == "small"
    assert platform.creates[1]["timeoutMs"] == 900_000


def test_delete_is_idempotent_with_shutdown(platform):
    c = client()

    async def go():
        session = await c.create(options=LizardSandboxClientOptions())
        await session.start()
        await c.delete(session)
        await c.delete(session)
        await session.aclose()
        assert await session._inner.running() is False

    run(go())
    deletes = [call for call in platform.calls if call[0] == "DELETE"]
    assert deletes == [("DELETE", "/api/sandboxes/sb-1", None)]


def test_runner_drives_a_sandbox_agent_with_a_scripted_model(platform):
    platform.shell = lambda cmd: ("provider works\n", "", 0) if "provider works" in cmd else ("", "", 0)
    model = ScriptedModel([
        [function_call("exec_command", {"cmd": "echo provider works"}, call_id="c1")],
        [assistant_message("Done.")],
    ])
    agent = SandboxAgent(name="lizard", model=model, capabilities=[Shell()])

    result = run(Runner.run(agent, "Run it.", run_config=RunConfig(
        tracing_disabled=True,
        sandbox=SandboxRunConfig(client=client(), options=LizardSandboxClientOptions(size="small")),
    )))

    model.assert_complete()
    outputs = [str(i.output) for i in result.new_items if i.type == "tool_call_output_item"]
    assert any("provider works" in o for o in outputs)
    assert platform.sandboxes["sb-1"]["status"] == "deleted"


def test_core_package_does_not_import_openai_agents():
    code = "import sys, lizard; assert 'agents' not in sys.modules, 'core imported agents'"
    subprocess.run([sys.executable, "-c", code], check=True)
