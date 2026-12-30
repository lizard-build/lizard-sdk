"""The Firecracker sandbox contract: pid events, binary writes, port tokens, fork,
file/process metadata and the exec-based code runner. No network."""
import base64
import contextlib
import json
from pathlib import Path

import httpx
import pytest

from lizard import CodeSandbox, ConflictError, LizardError, Sandbox
from lizard.code_interpreter._runner import SOURCE
from lizard.platform.client import PlatformClient

CONFIG = {"api_key": "liz_test", "api_url": "https://test.invalid"}


def sse(*events: str) -> str:
    return "".join(e + "\n\n" for e in events)


def fake_stream(monkeypatch, text: str, sent: list):
    @contextlib.contextmanager
    def stream(method, url, **kw):
        sent.append(kw["json"])
        yield httpx.Response(200, text=text)
    monkeypatch.setattr(httpx, "stream", stream)


def test_on_pid_asks_for_and_receives_the_pid(monkeypatch):
    sent = []
    fake_stream(monkeypatch, sse(": operation x", 'data: {"pid":1024}', 'data: {"stream":"stdout","line":"a"}',
                                 'event: exit\ndata: {"exitCode":4}'), sent)
    pids = []
    r = Sandbox("s", **CONFIG).process.exec_("echo a; exit 4", on_pid=pids.append)
    assert sent[0]["pidEvent"] is True
    assert pids == [1024]
    assert (r.stdout, r.exit_code) == ("a", 4)


def test_no_pid_event_without_on_pid(monkeypatch):
    sent = []
    fake_stream(monkeypatch, sse('data: {"stream":"stdout","line":"a"}', 'event: exit\ndata: {"exitCode":0}'), sent)
    Sandbox("s", **CONFIG).process.exec_("echo a", on_stdout=lambda _l: None)
    assert "pidEvent" not in sent[0]


def test_exec_waits_past_the_platforms_exec_timeout(monkeypatch):
    waits = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: waits.append(kw["timeout"]) or httpx.Response(
        200, json={"stdout": "", "stderr": "", "exitCode": 0}))
    process = Sandbox("s", **CONFIG).process
    process.exec_("sleep 100")
    process.exec_("sleep 1", timeout_ms=5_000)
    assert waits == [165, 20]


def test_exec_stream_without_exit_event_fails(monkeypatch):
    fake_stream(monkeypatch, sse('data: {"stream":"stdout","line":"partial"}'), [])
    with pytest.raises(LizardError, match="without exit status") as exc:
        Sandbox("s", **CONFIG).process.exec_("echo a", on_stdout=lambda _l: None)
    assert exc.value.code == "EXEC_STREAM_INCOMPLETE"


def test_exec_stream_reports_truncated(monkeypatch):
    fake_stream(monkeypatch, sse('data: {"stream":"stdout","line":"a"}',
                                 'event: exit\ndata: {"exitCode":0,"truncated":true}'), [])
    r = Sandbox("s", **CONFIG).process.exec_("yes", on_stdout=lambda _l: None)
    assert (r.stdout, r.exit_code, r.truncated) == ("a", 0, True)


def test_get_host_keeps_the_access_token(monkeypatch):
    answer = {"hostname": "s-3000.sandbox.eu.onlizard.com", "url": "https://s-3000.sandbox.eu.onlizard.com/?lizard_token=tok",
              "port": 3000, "accessToken": "tok"}
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(200, json=answer))
    sb = Sandbox("s", **CONFIG)
    assert sb.get_host(3000) == answer["hostname"]
    assert sb.access_token == "tok"
    exposed = sb.expose_port(3000)
    assert (exposed.hostname, exposed.url, exposed.port, exposed.access_token) == (answer["hostname"], answer["url"], 3000, "tok")


def test_get_host_raises_api_errors(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(409, json={"error": "crashed"}))
    with pytest.raises(ConflictError):
        Sandbox("s", **CONFIG).get_host(3000)


def mock_platform(sb, handler):
    pc = PlatformClient(sb._config)
    pc._http.close()
    pc._http = httpx.Client(base_url=CONFIG["api_url"], transport=httpx.MockTransport(handler))
    sb._pc = pc


def test_fork_returns_sandboxes_of_the_same_class():
    sb = CodeSandbox("s", **CONFIG)
    seen = []
    mock_platform(sb, lambda req: seen.append(json.loads(req.content)) or httpx.Response(201, json=[
        {"sandbox": {"sandboxId": "f1", "status": "running", "runtime": "firecracker"}},
        {"error": "Sandbox limit reached"},
    ]))
    forks = sb.fork(count=2)
    assert seen == [{"count": 2, "timeoutMs": 0}]
    assert isinstance(forks[0].sandbox, CodeSandbox) and forks[0].sandbox.sandbox_id == "f1"
    assert forks[0].ok and forks[0].info.runtime == "firecracker"
    assert forks[1].sandbox is None and forks[1].error == "Sandbox limit reached" and not forks[1].ok


def test_fork_volume_conflict():
    sb = Sandbox("s", **CONFIG)
    mock_platform(sb, lambda req: httpx.Response(409, json={"error": "A sandbox with a volume attached cannot be forked"}))
    with pytest.raises(ConflictError):
        sb.fork()


def test_snapshot_still_takes_scope_and_full_but_sends_neither():
    sb = Sandbox("s", **CONFIG)
    seen = []
    mock_platform(sb, lambda req: seen.append(json.loads(req.content)) or httpx.Response(
        200, json={"id": "snap1", "scope": "project"}))
    saved = sb.snapshot("base", scope="user", full=True)
    assert seen == [{"name": "base", "poolSize": 5}]
    assert saved["scope"] == "project"


def test_set_snapshot_scope_still_patches_and_returns_the_snapshot(monkeypatch):
    seen = []

    def handler(req):
        seen.append((req.method, str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"id": "snap1", "scope": "project"})

    original = httpx.Client.__init__
    monkeypatch.setattr(httpx.Client, "__init__", lambda self, *a, **kw: original(self, *a, **{**kw, "transport": httpx.MockTransport(handler)}))
    saved = Sandbox.set_snapshot_scope("snap1", "workspace", **CONFIG)
    assert seen == [("PATCH", "https://test.invalid/api/sandbox-snapshots/snap1", {"scope": "workspace"})]
    assert saved == {"id": "snap1", "scope": "project"}


def _mock_http(monkeypatch, handler):
    original = httpx.Client.__init__
    monkeypatch.setattr(httpx.Client, "__init__", lambda self, *a, **kw: original(self, *a, **{**kw, "transport": httpx.MockTransport(handler)}))


def test_snapshot_sends_account_wide_only_when_given():
    sb = Sandbox("s", **CONFIG)
    seen = []
    mock_platform(sb, lambda req: seen.append((str(req.url), json.loads(req.content))) or httpx.Response(
        200, json={"id": "snap1", "scope": "project", "accountWide": True}))
    saved = sb.snapshot("base", account_wide=True)
    sb.snapshot("base", account_wide=False)
    sb.snapshot("base")
    url = "https://test.invalid/api/sandboxes/s/snapshot"
    assert seen == [
        (url, {"name": "base", "poolSize": 5, "accountWide": True}),
        (url, {"name": "base", "poolSize": 5, "accountWide": False}),
        (url, {"name": "base", "poolSize": 5}),
    ]
    assert saved["accountWide"] is True


def test_set_snapshot_account_wide_patches_the_snapshot(monkeypatch):
    seen = []

    def handler(req):
        seen.append((req.method, str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"id": "snap1", "scope": "project", "accountWide": False})

    _mock_http(monkeypatch, handler)
    saved = Sandbox.set_snapshot_account_wide("snap1", False, **CONFIG)
    assert seen == [("PATCH", "https://test.invalid/api/sandbox-snapshots/snap1", {"accountWide": False})]
    assert saved["accountWide"] is False


def test_account_snapshots_not_allowed_surfaces_its_code(monkeypatch):
    _mock_http(monkeypatch, lambda req: httpx.Response(403, json={
        "code": "ACCOUNT_SNAPSHOTS_NOT_ALLOWED", "error": "Account-wide snapshots are not available on this account"}))
    with pytest.raises(LizardError) as info:
        Sandbox.set_snapshot_account_wide("snap1", True, **CONFIG)
    assert info.value.code == "ACCOUNT_SNAPSHOTS_NOT_ALLOWED"
    assert info.value.status_code == 403


def test_restore_passes_another_project_and_surfaces_snapshot_scope(monkeypatch):
    seen = []

    def handler(req):
        if "/api/sandbox-snapshots/" in str(req.url):
            return httpx.Response(200, json={"id": "snap1", "projectId": "p1", "region": "us-east-1", "accountWide": True})
        body = json.loads(req.content)
        seen.append(body)
        if body["projectId"] == "p9":
            return httpx.Response(403, json={"code": "SNAPSHOT_SCOPE", "error": "This snapshot cannot be restored in that project"})
        return httpx.Response(201, json={"sandboxId": "r1"})

    _mock_http(monkeypatch, handler)
    sb = Sandbox.restore("snap1", project_id="p2", **CONFIG)
    assert sb.sandbox_id == "r1"
    assert seen[0]["projectId"] == "p2" and seen[0]["snapshotId"] == "snap1"
    assert "size" not in seen[0]
    Sandbox.restore("snap1", size="large", **CONFIG)
    assert seen[1]["size"] == "large" and seen[1]["projectId"] == "p1"
    with pytest.raises(LizardError) as info:
        Sandbox.restore("snap1", project_id="p9", **CONFIG)
    assert info.value.code == "SNAPSHOT_SCOPE"
    assert info.value.status_code == 403


def test_platform_client_is_reused_and_closed():
    sb = Sandbox("s", **CONFIG)
    pc = sb._platform()
    assert sb._platform() is pc
    sb.close()
    assert pc._http.is_closed and sb._pc is None


def test_file_info_reads_mode_and_mod_time(monkeypatch):
    entry = {"type": "file", "name": "a", "path": "/tmp/a", "size": 3, "modTime": 1700000000000,
             "modifiedAt": 1700000000000, "mode": 420, "permissions": "-rw-r--r--", "owner": "user", "group": "user"}
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(200, json=[entry] if url.endswith("/list") else entry))
    fs = Sandbox("s", **CONFIG).fs
    for info in (fs.list("/tmp")[0], fs.stat("/tmp/a")):
        assert (info.mode, info.mod_time, info.permissions, info.owner, info.group) == (420, 1700000000000, "-rw-r--r--", "user", "user")


def test_process_info_shape(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(200, json=[
        {"pid": 7, "cmd": ["/bin/sh", "-c", "sleep 9"], "command": "/bin/sh -c sleep 9", "cwd": "/root", "tag": None}]))
    [p] = Sandbox("s", **CONFIG).process.list()
    assert (p.pid, p.cmd, p.command, p.cwd, p.started_at) == (7, ["/bin/sh", "-c", "sleep 9"], "/bin/sh -c sleep 9", "/root", 0)


def test_remove_and_watcher_close_use_the_sdk_timeout(monkeypatch):
    seen = []
    monkeypatch.setattr(httpx, "request", lambda method, url, **kw: seen.append(kw.get("timeout")) or httpx.Response(200, json={}))
    sb = Sandbox("s", **CONFIG)
    sb.fs.remove("/tmp/a")
    from lizard.sandbox.fs import Watcher
    Watcher("s", sb._config, "w1").close()
    assert seen == [60, 60]


def line(obj) -> str:
    return "data: " + json.dumps({"stream": "stdout", "line": json.dumps(obj)})


def test_run_code_through_exec(monkeypatch):
    result = json.dumps({"type": "result", "mime": "image/png", "data": "A" * 50})
    parts = [result[:20], result[20:40], result[40:]]
    sent = []
    fake_stream(monkeypatch, sse(
        line({"type": "stdout", "data": "hi\n"}),
        line({"type": "stderr", "data": "warn\n"}),
        *[line({"type": "part", "data": p, "end": i == len(parts) - 1}) for i, p in enumerate(parts)],
        line({"type": "error", "name": "ZeroDivisionError", "message": "division by zero", "traceback": "tb"}),
        line({"type": "done", "execution_count": 3}),
        'event: exit\ndata: {"exitCode":0}',
    ), sent)
    out = []
    run = CodeSandbox("c1", **CONFIG).run_code("1/0", envs={"A": "1"}, on_stdout=out.append)
    cmd = sent[0]["cmd"]
    assert cmd[:3] == ["python3", "-c", SOURCE]
    assert json.loads(base64.b64decode(cmd[3])) == {"action": "run", "code": "1/0", "envs": {"A": "1"}, "timeout": 60, "language": "python"}
    assert (run.stdout, run.stderr, out) == ("hi\n", "warn\n", ["hi\n"])
    assert [(r.mime, r.data) for r in run.results] == [("image/png", "A" * 50)]
    assert run.error.name == "ZeroDivisionError" and run.execution_count == 3


def test_run_code_fails_loudly_without_python(monkeypatch):
    fake_stream(monkeypatch, sse('data: {"stream":"stderr","line":"sh: python3: not found"}', 'event: exit\ndata: {"exitCode":127}'), [])
    with pytest.raises(LizardError, match="python3"):
        CodeSandbox("c1", **CONFIG).run_code("1")


def test_run_code_cut_off_at_the_exec_limit_fails(monkeypatch):
    fake_stream(monkeypatch, sse(line({"type": "stdout", "data": "x" * 100}),
                                 'event: exit\ndata: {"exitCode":0,"truncated":true}'), [])
    with pytest.raises(LizardError, match="512 KiB"):
        CodeSandbox("c1", **CONFIG).run_code("print('x' * 10**7)")


def test_run_code_names_the_exec_limit_when_the_first_event_did_not_fit(monkeypatch):
    # One 1 MB print or a large chart: the only line is cut, so no event can be read.
    cut = json.dumps({"stream": "stdout", "line": '{"type":"part","data":"' + "x" * 100})
    fake_stream(monkeypatch, sse(f"data: {cut}", 'event: exit\ndata: {"exitCode":0,"truncated":true}'), [])
    with pytest.raises(LizardError, match="512 KiB") as error:
        CodeSandbox("c1", **CONFIG).run_code("print('x' * 10**6)")
    assert "python3" not in str(error.value)


def test_run_code_without_done_event_fails(monkeypatch):
    fake_stream(monkeypatch, sse(line({"type": "stdout", "data": "hi\n"}), 'event: exit\ndata: {"exitCode":0}'), [])
    with pytest.raises(LizardError, match="before the run finished"):
        CodeSandbox("c1", **CONFIG).run_code("1")


def test_runner_matches_the_js_copy():
    ts = (Path(__file__).parents[2] / "js/src/code-interpreter/runner.ts").read_text()
    assert ts[ts.index("String.raw`") + len("String.raw`"):ts.rindex("`")] == SOURCE


def test_internet_access_false_is_sent_only_when_asked(monkeypatch):
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append(kw["json"]) or httpx.Response(
        201, json={"sandboxId": "s", "internetAccess": "internetAccess" not in kw["json"]}))
    Sandbox.create("base", project_id="p1", **CONFIG)
    Sandbox.create("base", project_id="p1", internet_access=False, **CONFIG)
    assert "internetAccess" not in sent[0]
    assert sent[1]["internetAccess"] is False


def test_internet_access_false_ignored_by_the_server_deletes_the_sandbox(monkeypatch):
    deleted = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(201, json={"sandboxId": "s9"}))
    monkeypatch.setattr(httpx, "delete", lambda url, **kw: deleted.append(url) or httpx.Response(200, json={}))
    with pytest.raises(LizardError):
        Sandbox.create("base", project_id="p1", internet_access=False, **CONFIG)
    assert deleted == ["https://test.invalid/api/sandboxes/s9"]


def test_allowed_hosts_sent_with_no_internet(monkeypatch):
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append(kw["json"]) or httpx.Response(
        201, json={"sandboxId": "s", "internetAccess": False, "allowedHosts": ["pypi.org"]}))
    Sandbox.create("base", project_id="p1", allowed_hosts=["pypi.org"], **CONFIG)
    assert sent[0]["internetAccess"] is False
    assert sent[0]["allowedHosts"] == ["pypi.org"]


def test_allowed_hosts_ignored_by_the_server_deletes_the_sandbox(monkeypatch):
    deleted = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(201, json={"sandboxId": "s8", "internetAccess": False}))
    monkeypatch.setattr(httpx, "delete", lambda url, **kw: deleted.append(url) or httpx.Response(200, json={}))
    with pytest.raises(LizardError, match="allowed_hosts"):
        Sandbox.create("base", project_id="p1", allowed_hosts=["pypi.org"], **CONFIG)
    assert deleted == ["https://test.invalid/api/sandboxes/s8"]


def test_pause_never_asks_for_memory():
    sb = Sandbox("s", **CONFIG)
    seen = []
    import httpx as _httpx
    real = _httpx.post
    _httpx.post = lambda url, **kw: (seen.append(kw.get("json")), _httpx.Response(200, json={}))[1]
    try:
        assert sb.pause(full=True) is True
        assert sb.pause(fast=True, memory=True) is True
    finally:
        _httpx.post = real
    assert seen == [None, None]


def test_schedule_never_sends_keep_memory_true():
    assert "keepMemory" not in Sandbox._schedule_body(every="5m", command="x", keep_memory=True)
    assert Sandbox._schedule_body(every="5m", command="x", keep_memory=False)["keepMemory"] is False


def test_on_timeout_is_sent_only_when_asked(monkeypatch):
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append((url, kw["json"])) or httpx.Response(
        201, json={"sandboxId": "s", "onTimeout": kw["json"].get("onTimeout", "delete")}))
    Sandbox.create("base", project_id="p1", **CONFIG)
    sb = Sandbox.create("base", project_id="p1", on_timeout="pause", **CONFIG)
    assert "onTimeout" not in sent[0][1]
    assert sent[1][1]["onTimeout"] == "pause"
    sb.set_timeout(7_200_000)
    sb.set_timeout(7_200_000, on_timeout="delete")
    assert sent[2] == ("https://test.invalid/api/sandboxes/s/timeout", {"timeoutMs": 7_200_000})
    assert sent[3][1] == {"timeoutMs": 7_200_000, "onTimeout": "delete"}


def test_idle_timeout_is_sent_only_when_asked(monkeypatch):
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append((url, kw["json"])) or httpx.Response(
        201, json={"sandboxId": "s", "idleTimeoutMs": kw["json"].get("idleTimeoutMs")}))
    Sandbox.create("base", project_id="p1", **CONFIG)
    sb = Sandbox.create("base", project_id="p1", idle_timeout_ms=900_000, **CONFIG)
    assert "idleTimeoutMs" not in sent[0][1]
    assert sent[1][1]["idleTimeoutMs"] == 900_000
    sb.set_idle_timeout(3_600_000)
    sb.set_idle_timeout(None)
    assert sent[2] == ("https://test.invalid/api/sandboxes/s/idle-timeout", {"idleTimeoutMs": 3_600_000})
    assert sent[3][1] == {"idleTimeoutMs": None}
