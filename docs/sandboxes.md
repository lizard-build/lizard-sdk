# Sandbox reference

[TypeScript quickstart](../packages/js/README.md) · [Python quickstart](../packages/python/README.md) · [Platform guide](platform.md)

Sandboxes run Linux code in Firecracker microVMs. `Sandbox` provides shell commands, files, ports, pause/resume, snapshots and fork; `CodeSandbox` adds stateful code execution. Each sandbox needs an API key and a project.

## Runtime and isolation

Lizard Sandboxes run as Firecracker microVMs, each with its own kernel. If a sandbox cannot start, creation fails with an error. See [runtime and templates](https://lizard.build/docs/sandboxes/#runtime-and-templates).

## Configuration

| TypeScript option | Python option | Purpose |
| --- | --- | --- |
| `project` | `project` | Project ID, slug or unique name |
| `projectId` | `project_id` | Exact ID for static `Sandbox.create()`; takes precedence over `project` |
| `apiKey` | `api_key` | API key; defaults to `LIZARD_API_KEY` |
| `apiUrl` | `api_url` | API base URL; defaults to `LIZARD_API_URL` or `https://lizard.build` |
| `size` | `size` | `'nano'` (0.5 vCPU / 1 GB, $0.00405/h; one vCPU held to half a core; `base`, `claude` and `codex` templates only), `'mini'` (1 vCPU / 2 GB, $0.0081/h; `base`, `claude`, `codex` and `interpreter` templates only), `'small'` (2 vCPU / 4 GB, $0.0162/h), `'medium'` (4 vCPU / 8 GB, $0.0324/h), `'large'` (8 vCPU / 16 GB, $0.0648/h) or `'big'` (16 vCPU / 32 GB, $0.1296/h; paid plans only; `base`, `claude`, `codex`, `interpreter` and `desktop` templates only); Nano, Mini and Big take no volume. Default `'medium'`, `'small'` on the Pro trial. The trial runs up to 4 vCPU at a time (1 Medium, 2 Small, 4 Mini or 8 Nano, or a mix), in US regions only; Large and Big unlock after the first payment (403 `SANDBOX_SIZE_NOT_ALLOWED` for them, `TRIAL_SANDBOX_REGION`, or `TRIAL_SIZE_RUNNING` for a sandbox that would go over 4 vCPU). Ignored when restoring a snapshot |
| `snapshotId` | `snapshot_id` | Create from a private saved snapshot; see [Snapshots](#pause-resume-snapshots-and-fork) |
| `timeoutMs` | `timeout_ms` | Sandbox lifetime on `create()`; default 300,000 ms. On the Pro trial at most 3,600,000 (1 hour): `0` gets 1 hour, longer fails with 403 `TRIAL_SANDBOX_LIFETIME`, and `setTimeout` / `set_timeout` cannot move it past 1 hour from creation |
| `onTimeout` | `on_timeout` | What the end of the lifetime does: `'delete'` (default) or `'pause'` (paused files only; a resume runs with no lifetime until `setTimeout` / `set_timeout` sets one). Also on `restore()` and `setTimeout` |
| `idleTimeoutMs` | `idle_timeout_ms` | Pause the sandbox (files only) once it has been idle this long, 60000–604800000 ms; off by default. Idle = almost no CPU, almost nothing sent, no API calls on it. Also on `restore()`; change with `setIdleTimeout` / `set_idle_timeout`. Firecracker only (400 `IDLE_PAUSE_UNSUPPORTED`); not every account yet (403 `IDLE_PAUSE_UNAVAILABLE`) |
| `envs` | `envs` | Environment variables set in the sandbox, visible to every command |
| `metadata` | `metadata` | Your own string labels, returned by `getInfo()` / `get_info()` |
| `region` | `region` | Region ID; default `us-east-1`, or the volume's or snapshot's region when you pass one |
| `volumeName` / `volumeId` | `volume_name` / `volume_id` | Attach a persistent volume at `/workspace` |
| `lizardToken` | `lizard_token` | Inject a Lizard key for tools inside the sandbox |
| `environment` | `environment` | Start with the variables of one of the project's named [environments](#environments) instead of its default ones |

`Lizard({ project })` / `Lizard(project=...)` resolves the project for sandbox creation and volumes. Its `create()` passes that project to `Sandbox.create()`, so `lizard.create(template)` and `Sandbox.create(template, { project })` / `Sandbox.create(template, project=...)` send the same request; both are stable. `project` is optional for platform APIs. Use an exact project ID when names are ambiguous. Configuration comes from the environment or explicit options; the SDK does not load `.env` files itself.

Billing is flat by size, per second while the sandbox runs, including idle time. CPU and RAM are included. The sandbox egress allowance is [2 TB per account over a rolling 30 days](https://lizard.build/docs/platform/limits/#sandbox-egress), with no separate per-GB charge. A successful pause stops compute charges. A paused sandbox costs $0.14 per GB-month of used disk space until you resume or delete it, and so does each snapshot until you delete it. Persistent Volumes bill separately, including while paused. A sandbox restored from a snapshot runs at the snapshot's size unless you pass `size` (`Sandbox.restore(id, { size: 'large' })` / `Sandbox.restore(id, size="large")`, or `size` on create): a snapshot taken since 2026-11-11 starts at any size and is billed flat at that size; an older one keeps its own size. There are no `cpus` / `memoryMb` options.

The default template is `base`. Choose a template from the current catalog. Enabled templates include `base`, `codex`, `interpreter` and `desktop` (see [Desktop](#desktop-computer-use)); availability depends on the region and pool capacity. `interpreter` includes Python and common data libraries. Check tool versions inside your sandbox. The public CLI does not provide a custom-template upload flow.

The SDK and CLI default to a five-minute lifetime. The raw API and dashboard default to no expiration. Set an explicit lifetime: `timeoutMs: 0` at creation disables expiration; a positive value sets a deadline. `setTimeout` accepts 1000–2147483647 ms, not zero. Commands do not reset the deadline. This is not an idle timer. By default the end of the lifetime deletes the sandbox; `onTimeout: 'pause'` / `on_timeout="pause"` (on create, restore and `setTimeout` / `set_timeout`) pauses it instead, files only, and a resume runs with no lifetime until one is set again. Firecracker sandboxes only (400 `ON_TIMEOUT_PAUSE_UNSUPPORTED`); not on the Pro trial (403 `TRIAL_ON_TIMEOUT_PAUSE`). For an idle timer, see `idleTimeoutMs` / `idle_timeout_ms`: the sandbox is paused, files only, once it has been idle that long (1 minute to 7 days; Firecracker only; not every account has it yet, 403 `IDLE_PAUSE_UNAVAILABLE`).

## Commands and output

These snippets assume a running `sandbox`. Use them inside the `try/finally` or `with` block from the quickstart.

```ts
const result = await sandbox.process.exec('printf "hello\\n"', {
  timeoutMs: 30_000,
  onStdout: chunk => process.stdout.write(chunk),
  onStderr: chunk => process.stderr.write(chunk),
})
if (result.exitCode !== 0) throw new Error(result.stderr)
```

```python
result = sandbox.process.exec_(
    'printf "hello\\n"',
    timeout_ms=30_000,
    on_stdout=lambda chunk: print(chunk, end=""),
    on_stderr=lambda chunk: print(chunk, end=""),
)
if result.exit_code != 0:
    raise RuntimeError(result.stderr)
```

Both return stdout, stderr and an exit code. A nonzero command exit code is a result you must check; request failures throw or raise. Adding an output callback enables streaming while the method still waits for completion. `onPid` / `on_pid` is called once with the process's pid before any output, so a running command can be signalled with `process.kill(pid)`.

Command results contain stdout, stderr, and the exit code. Command timeouts are limited to 1–600 seconds. Without `timeoutMs` / `timeout_ms`, the SDK stops waiting after 60 s, though the server would wait up to 150 s; then TypeScript throws a `DOMException` named `TimeoutError` (not the SDK's `TimeoutError` class) and Python raises `httpx.ReadTimeout`, not a `LizardError`. Set `timeoutMs` for any command that may run longer than a minute. The options `envs`, `workdir` and `user` (e.g. `user: 'user'`, the template's unprivileged account) apply to that command; create-time `envs` apply to every command.

| Process control | TypeScript | Python |
| --- | --- | --- |
| List commands started with `exec` | `process.list()` → `{ pid, cmd: string[], command, cwd, tag }` | `process.list()` → `ProcessInfo` |
| Signal a command and its children | `process.kill(pid, 'SIGKILL')` | `process.kill(pid, "SIGKILL")` |

`kill` signals the whole process tree, so a shell's children die with it.

## Files

| Operation | TypeScript | Python |
| --- | --- | --- |
| Write text or bytes | `fs.write(path, data)` | `fs.write(path, data)` |
| Read text | `fs.read(path)` | `fs.read(path)` |
| Read bytes | `fs.readBytes(path)` | `fs.read_bytes(path)` |
| List a directory | `fs.list(path)` | `fs.list(path)` |
| Inspect a path | `fs.stat(path)` | `fs.stat(path)` |
| Create a directory | `fs.makeDir(path)` | `fs.make_dir(path)` |
| Move a path | `fs.move(from, to)` | `fs.move(src, dst)` |
| Remove a path | `fs.remove(path)` | `fs.remove(path)` |

Use absolute paths. Writes accept text (stored as UTF-8) or bytes, which are sent base64-encoded and stored exactly; read binary files back with `readBytes()` / `read_bytes()`. Pass `user` to write or read as that Linux user (the file is then owned by it). A missing path raises `NotFoundError`. `list()` and `stat()` entries carry `type` (`'file'` / `'dir'`), `size`, `mode` (a number, e.g. `0o644`), `permissions` (`-rw-r--r--`), `owner`, `group` and `modTime` (unix ms). `move()` creates the destination's parent directories. File watching is not available yet (HTTP 501).

## Python execution

Run Python with the `interpreter` template. Each process command starts a separate Python process, so Python variables do not survive between calls; use [`CodeSandbox`](#run-code-codesandbox) when they should.

```ts
import { Sandbox } from '@lizard-build/sdk';

const sandbox = await Sandbox.create('interpreter', {
  projectId: 'proj_123', timeoutMs: 300_000,
});
try {
  const result = await sandbox.process.exec("python -c 'print(2 ** 10)'");
  console.log(result.stdout, result.stderr, result.exitCode);
} finally {
  await sandbox.kill();
}
```

```python
from lizard import Sandbox

sandbox = Sandbox.create("interpreter", project_id="proj_123", timeout_ms=300_000)
try:
    result = sandbox.process.exec_("python -c 'print(2 ** 10)'")
    print(result.stdout, result.stderr, result.exit_code)
finally:
    sandbox.kill()
```

## Run code (CodeSandbox)

`CodeSandbox` boots the `interpreter` template and runs code through the same exec API as `process.exec`; there is no extra server or port. Python runs in a **persistent Jupyter kernel** per context inside the sandbox, so variables, imports and functions survive between calls.

```ts
import { CodeSandbox } from '@lizard-build/sdk'

const sandbox = await CodeSandbox.create({ projectId })
try {
  await sandbox.runCode('import pandas as pd\ndf = pd.DataFrame({"x": [1, 2, 3]})')
  const run = await sandbox.runCode('int(df.x.sum())')
  const out = run.results[0]
  if (out?.type === 'result') console.log(out.data)   // "6"
  const bad = await sandbox.runCode('1/0')
  console.log(bad.error?.name)       // "ZeroDivisionError"
} finally {
  await sandbox.kill()
}
```

```python
from lizard import CodeSandbox

with CodeSandbox.create(project_id=project_id) as sandbox:
    sandbox.run_code('import pandas as pd\ndf = pd.DataFrame({"x": [1, 2, 3]})')
    run = sandbox.run_code("int(df.x.sum())")
    print(run.results[0].data)      # "6"
    print(sandbox.run_code("1/0").error.name)  # "ZeroDivisionError"
```

An `Execution` has `stdout`, `stderr`, `results` (rich output: the value of the last expression as `text/plain`, matplotlib charts and images as base64 `image/png`, HTML, ...), `error` (`name`, `message`, `traceback`) and `executionCount`. A code error is a result; request failures throw or raise.

- **Contexts.** `createContext({ language, cwd })` / `create_context(language, cwd)` starts a separate kernel with its own variables and working directory; pass it as `context`. `listContexts()`, `restartContext(ctx)` (clears its state) and `deleteContext(ctx)` manage them. Without a context, each language uses its own default one.
- **Timeouts.** `timeoutMs` / `timeout_ms` (default 60 s) bounds one call. A Python kernel that runs past it is interrupted, keeps its state, and the result's `error.name` is `TimeoutError`.
- **`envs`** apply to that one call.
- **Other languages.** `bash` and `javascript` run each call as a fresh process: no state carries over and `results` stays empty. `javascript` needs `node`; the `interpreter` template ships Node 22. On a template without Jupyter (e.g. `base`), Python also runs as a fresh process per call.
- Kernels live in the sandbox's memory, so their variables do not survive `pause()`/`resume()` and are not copied by `snapshot()` or `fork()`: those keep files only. Re-run your setup code in the resumed, restored or forked sandbox (or save what you need to files).

## HTTP ports

After starting an HTTP server that listens on `0.0.0.0` inside the sandbox, publish its port. The port is **private**: every request needs the sandbox's access token, as the `X-Lizard-Access-Token` header, or once as `?lizard_token=<token>` in a browser (which then gets a cookie).

```ts
const { hostname, url, accessToken } = await sandbox.exposePort(3000)
console.log(url) // open in a browser; it carries the token
const res = await fetch(`https://${hostname}/api`, { headers: { 'X-Lizard-Access-Token': accessToken } })
// When the route is no longer needed:
await sandbox.unexpose(3000)
```

```python
exposed = sandbox.expose_port(3000)
print(exposed.url)  # open in a browser; it carries the token
res = httpx.get(f"https://{exposed.hostname}/api", headers={"X-Lizard-Access-Token": exposed.access_token})
# When the route is no longer needed:
sandbox.unexpose(3000)
```

`getHost(port)` / `get_host(port)` does the same and returns only the **hostname without a scheme**; it also stores the token on the sandbox as `sandbox.accessToken` / `sandbox.access_token`. Keep the sandbox and server running while using the route.

## Persistent files

Attached volumes mount at `/workspace`. Only files on that attached volume survive the sandbox; without a volume, `/workspace` is temporary. Each volume allows one sandbox attachment at a time; `attachedTo` / `attached_to` on its info names that sandbox. A sandbox with a volume attached cannot be forked. Other paths and in-memory state do not survive a stopped sandbox. A volume is node-local, so the platform places the sandbox in the volume's region. Omit `region` when attaching a volume.

```ts
import { Lizard } from '@lizard-build/sdk'

const lizard = new Lizard({ project: 'my-project' })
await lizard.volumes.getOrCreate('agent-files', { sizeGb: 10 })

const first = await lizard.create('base', { volumeName: 'agent-files' })
try {
  await first.fs.write('/workspace/notes.txt', 'Saved for the next session')
} finally {
  await first.kill()
}

const second = await lizard.create('base', { volumeName: 'agent-files' })
try {
  console.log(await second.fs.read('/workspace/notes.txt'))
} finally {
  await second.kill()
}
```

```python
from lizard import Lizard

lizard = Lizard(project="my-project")
lizard.volumes.get_or_create("agent-files", size_gb=10)

with lizard.create("base", volume_name="agent-files") as first:
    first.fs.write("/workspace/notes.txt", "Saved for the next session")

with lizard.create("base", volume_name="agent-files") as second:
    print(second.fs.read("/workspace/notes.txt"))
```

This example keeps the volume for future sessions. A volume's name is unique within a project; `getOrCreate` returns the existing volume when the name is taken, while `create` raises `ConflictError`. New volumes are 1–50 GB (default 5). Use `volumes.list()` and `volumes.get(nameOrId)` to find it later; `volumes.delete(nameOrId)` permanently removes it and its files. Static `Volume` methods take an explicit project ID.

### Resizing a volume

`volumes.resize(nameOrId, sizeGb)` grows a volume in place. It works while a sandbox has the volume attached: the sandbox keeps running and sees the new size. A volume cannot shrink; a smaller size fails with `LizardError` (HTTP 400, `code: 'volume_shrink_unsupported'`). `getOrCreate` never changes an existing volume's size.

Older volumes are the exception: they can shrink, as long as at least 10% of the new size stays free; otherwise the call fails with `code: 'volume_too_full_to_shrink'`.

```ts
const info = await lizard.volumes.resize('agent-files', 20)   // VolumeInfo, sizeGb: 20
```

```python
info = lizard.volumes.resize("agent-files", 20)               # VolumeInfo, size_gb=20
```

In Python the classmethod is `Volume.resize(project_id, name_or_id, size_gb)` and the instance method is `volume.resize_to(project_id, size_gb)`, because a class cannot have both under one name (the same reason delete is `Volume.remove` / `volume.delete`).

Error codes: `volume_shrink_unsupported` (a smaller size), `volume_too_large` (above the size limit) and `volume_not_resizable` (an app's volume, not a sandbox volume) raise `LizardError`; `volume_too_full_to_shrink`, `volume_resize_in_progress` and `volume_not_provisioned` (a just-created volume; retry in a few seconds) raise `ConflictError`; `volume_capacity_unavailable` (no room on the volume's node) raises `LizardError`; `volume_resize_timeout` raises `TimeoutError` and leaves the size unchanged; `invalid_volume_size` means outside the project's limits.

### Shared volumes

A shared volume is one disk that several running sandboxes of a project mount at the same time, each at a path you choose, read/write or read-only. `us-east-1` only.

```ts
const vol = await lizard.sharedVolumes.create('team', { sizeGb: 20 })
await lizard.sharedVolumes.attach(vol.id, first.sandboxId, { path: '/mnt/team' })
await lizard.sharedVolumes.attach(vol.id, second.sandboxId, { path: '/mnt/team', readOnly: true })
```

```python
vol = lizard.shared_volumes.create("team", size_gb=20)
lizard.shared_volumes.attach(vol.id, first.sandbox_id, path="/mnt/team")
lizard.shared_volumes.attach(vol.id, second.sandbox_id, path="/mnt/team", read_only=True)
```

`list()`, `get(id)`, `detach(id, sandboxId)` and `delete(id)` do the rest; `delete` removes every file and raises `ConflictError` while a sandbox mounts the volume.

- Large files go at tens of MB/s. Many small files (`node_modules`, git checkouts, builds) are many times slower than on the sandbox's own disk: keep those local.
- 1 to 100 GB, fixed at create; the whole size is billed until it is deleted. 20 volumes and 200 GB per account, or 2 and 10 GB before the first payment.
- There is one copy and no backup, and a snapshot does not include the files.
- A paused sandbox lets go of the volume and mounts it again after a resume, usually within seconds. Until `mountpoint -q /mnt/team` succeeds, the path is a plain folder on the sandbox's own disk.

## Lifecycle

| Task | TypeScript | Python |
| --- | --- | --- |
| Reconnect by ID | `Sandbox.connect(id)` | `Sandbox.connect(id)` |
| Get status | `sandbox.getInfo()` | `sandbox.get_info()` |
| Change lifetime | `sandbox.setTimeout(ms)` (`{ onTimeout }` optional) | `sandbox.set_timeout(ms)` (`on_timeout=` optional) |
| Pause after idle (or never: `null` / `None`) | `sandbox.setIdleTimeout(ms)` | `sandbox.set_idle_timeout(ms)` |
| List sandboxes in a project | `Sandbox.list({ projectId })` | `Sandbox.list(project_id=...)` |
| Kill a sandbox | `sandbox.kill()` | `sandbox.kill()` |

`connect()` checks sandbox metadata without changing its state. It does not recreate an expired sandbox. `Lizard.list()` lists sandboxes visible to the credential; it does not filter by the client's project. Use `Sandbox.list()` with the project ID for a project-specific list.

## Pause, resume, snapshots and fork

Pause, snapshots and fork keep **files**: running processes end, and a resumed, restored or forked sandbox boots fresh with them. A fork copies a running sandbox's files into new sandboxes; each copy boots fresh (no memory or running processes), and the source keeps running.

| Operation | TypeScript | Python | Notes |
| --- | --- | --- | --- |
| Pause / resume | `pause()`, `resume()`, `waitForStatus(s)` | `pause()`, `resume()`, `wait_for_status(s)` | Same ID and files (~1 s at any RAM); processes end and the resume boots fresh |
| Snapshot | `snapshot(name)` | `snapshot(name)` | `ready` when the call returns (about 2 s); the source keeps running |
| Restore | `Sandbox.restore(snapshotId)` | `Sandbox.restore(snapshot_id)` | A new sandbox from the snapshot in about 0.4 s, in the snapshot's own project; restore as often as you like |
| Fork | `fork({ count })` | `fork(count=...)` | 1–100 copies of a running sandbox's files, each booting fresh, within the account's running-sandbox limit; the source keeps running with its ID and expiration |

```ts
const source = await Sandbox.create('base', { projectId })
let snapshotId: string | undefined
const copies: Sandbox[] = []
try {
  await source.process.exec("nohup sh -c 'i=0; while true; do i=$((i+1)); echo $i > /tmp/n; sleep 1; done' >/dev/null 2>&1 &")
  await source.pause()                           // files only: the counter stops
  await source.waitForStatus('paused')
  await source.resume()
  await source.waitForStatus('running')          // booted fresh: start processes again

  await source.process.exec("nohup sh -c 'i=0; while true; do i=$((i+1)); echo $i > /tmp/n; sleep 1; done' >/dev/null 2>&1 &")
  const saved = await source.snapshot('counter')  // status 'ready'; files only
  snapshotId = saved.id
  copies.push(await Sandbox.restore(saved.id))

  for (const f of await source.fork({ count: 2 })) {
    if (f.sandbox) copies.push(f.sandbox)
    else console.warn('fork failed:', f.error)
  }
} finally {
  for (const c of copies) await c.kill()
  if (snapshotId) await Sandbox.deleteSnapshot(snapshotId)
  await source.kill()
}
```

```python
source = Sandbox.create("base", project_id=project_id)
saved = None
copies = []
try:
    source.process.exec_("nohup sh -c 'i=0; while true; do i=$((i+1)); echo $i > /tmp/n; sleep 1; done' >/dev/null 2>&1 &")
    source.pause()                              # files only: the counter stops
    source.wait_for_status("paused")
    source.resume()
    source.wait_for_status("running")          # booted fresh: start processes again

    source.process.exec_("nohup sh -c 'i=0; while true; do i=$((i+1)); echo $i > /tmp/n; sleep 1; done' >/dev/null 2>&1 &")
    saved = source.snapshot("counter")         # status "ready"; files only
    copies.append(Sandbox.restore(saved["id"]))

    for f in source.fork(count=2):
        if f.sandbox:
            copies.append(f.sandbox)
        else:
            print("fork failed:", f.error)
finally:
    for c in copies:
        c.kill()
    if saved:
        Sandbox.delete_snapshot(saved["id"])
    source.kill()
```

`fork()` returns one entry per requested copy, in order: `{ sandbox, info }` (Python: a `ForkResult` with `sandbox` and `info`) or `{ error }` for a copy that could not be made, e.g. because of the account's sandbox limit. Each copy counts as a sandbox start against that limit and is billed like its source. Each copy boots fresh with the source's files, size, env and network, so start the processes you need again in each copy (the counter above does not run in the forks). The source is frozen for a moment during the capture, then keeps running. A sandbox with a volume attached cannot be forked (`ConflictError`).

A snapshot restores only in its own project and region. The user who took it and the members of its project can restore it. `Sandbox.restore(id)` starts the copy there. Naming any other project, with `Sandbox.restore(id, { projectId })` / `Sandbox.restore(id, project_id=...)` or `Sandbox.create({ snapshotId, projectId })`, fails with `403` (`SNAPSHOT_SCOPE`), unless the snapshot is account-wide (below). A snapshot's `scope` field is always `'project'`. The `scope` option of `snapshot()` and `Sandbox.setSnapshotScope` / `Sandbox.set_snapshot_scope` are deprecated and change nothing; they remain so old code keeps running.

**Account-wide snapshots.** An account-wide snapshot restores in any project of any workspace with the same owner, still in its own region. Make one when you take it, or turn it on or off later; every snapshot carries `accountWide: true | false`:

```ts
const saved = await sandbox.snapshot('base', { accountWide: true })
await Sandbox.restore(saved.id, { projectId: otherProjectId })    // a project of another workspace you own
await Sandbox.setSnapshotAccountWide(saved.id, false)              // back to its own project only
```

```python
saved = sandbox.snapshot("base", account_wide=True)
Sandbox.restore(saved["id"], project_id=other_project_id)
Sandbox.set_snapshot_account_wide(saved["id"], False)
```

An account that may not make account-wide snapshots gets `403` with `code` `ACCOUNT_SNAPSHOTS_NOT_ALLOWED` (`AuthenticationError`). Restoring one into a workspace with a different owner fails with `403` (`SNAPSHOT_SCOPE`).

**Restoring with a volume.** `Sandbox.restore(id, { volumeId })` / `Sandbox.restore(id, volume_id=...)` mounts a volume at `/workspace` in the restored sandbox, so one snapshot (say, an agent with its tools installed) can start many sandboxes that each keep their own files. The volume must be in the snapshot's project and region and not attached elsewhere. Take that snapshot from a sandbox **without** a volume: a snapshot taken with one attached (`sourceVolume: true`) has that volume mounted in its saved memory and cannot take a different one. Snapshots from before this feature (`sourceVolume: null`) cannot take a volume either.

**Scoped API keys.** A key limited to a workspace or project sees, restores and deletes only the snapshots inside its scope.

Use `Sandbox.getSnapshot(id)` / `Sandbox.get_snapshot(id)` to inspect a snapshot, `Sandbox.snapshots(projectId)` to list a project's, `Sandbox.mySnapshots()` / `Sandbox.my_snapshots()` to list every snapshot you took, and `Sandbox.deleteSnapshot(id)` / `Sandbox.delete_snapshot(id)` to remove one; deleting a snapshot keeps sandboxes already restored from it running. `Sandbox.create({ snapshotId, projectId })` / `Sandbox.create(snapshot_id=..., project_id=...)` is the same as `restore`. `waitForSnapshot` / `wait_for_snapshot` returns immediately for a Firecracker snapshot.

`poolSize`, `setSnapshotWarmPool` and `pauseSnapshot` / `resumeSnapshot` manage warm copies of older snapshots. Firecracker snapshots ignore them.

## Schedules (wake, run, sleep)

The platform can wake a paused sandbox on a timer, once at a time or on a webhook, run a prompt (the coding agent) or a shell
command in it, and put it back to sleep. You pay only while it is awake; files in `/workspace`
carry over between runs. A sandbox that was already running is left running.

```ts
const sandbox = await Sandbox.create('claude', { projectId, onTimeout: 'pause' })
const s = await sandbox.schedule({ every: '5m', prompt: 'Continue the research in /workspace/research; append findings to notes.md' })
// or a command, on a cron:
await sandbox.schedule({ cron: '0 9 * * mon-fri', timezone: 'Europe/Berlin', command: './report.sh', timeoutSeconds: 900 })
// once, at the next 14:30 there:
await sandbox.schedule({ at: '14:30', timezone: 'Europe/Berlin', prompt: 'Go on with TODO.md' })
// on each POST to webhookUrl:
const { webhookUrl } = await sandbox.schedule({ webhook: true, command: 'python3 on_event.py "$LIZARD_EVENTS"' })
await Sandbox.runSchedule(s.id)                      // now
const runs = await Sandbox.scheduleRuns(s.id)        // status, output, error, exitCode, durationMs
await Sandbox.updateSchedule(s.id, { enabled: false })
await Sandbox.deleteSchedule(s.id)
```

```python
sandbox = Sandbox.create("claude", project_id=project_id, on_timeout="pause")
s = sandbox.schedule(every="5m", prompt="Continue the research in /workspace/research")
sandbox.schedule(at="14:30", timezone="Europe/Berlin", prompt="Go on with TODO.md")
hook = sandbox.schedule(webhook=True, command='python3 on_event.py "$LIZARD_EVENTS"')["webhookUrl"]
Sandbox.run_schedule(s["id"])
runs = Sandbox.schedule_runs(s["id"])
Sandbox.update_schedule(s["id"], enabled=False)
Sandbox.delete_schedule(s["id"])
```

- One of `every` ("5m", "1h"; 1 minute to 30 days), `cron` (5 fields, with `timezone`), `at` and
  `webhook`; `prompt` or `command`. Once a day at 09:00 on weekdays is `cron: '0 9 * * 1-5'`.
- `at` runs once: "2027-01-31T14:30:00Z", or in `timezone` "2027-01-31T14:30" or "14:30". Then the
  schedule is off; a new `at` turns it on again.
- `webhook: true` runs on each `POST` to `webhookUrl`. Whoever has that address can start a run: keep it
  secret, and replace it with `newWebhookUrl: true` (`new_webhook_url=True`). A command finds what was
  sent in the file `$LIZARD_EVENTS`, a JSON array of `{ receivedAt, headers, query, body }`; a prompt gets it
  at its end. Events that arrive during a run wait, and the next run gets all of them (256 KB each, 1 MB
  waiting, then 429).
- Each prompt run is a new agent conversation: keep state in files. A command runs in `/workspace`
  as root; success is exit code 0.
- A prompt needs a sandbox with a coding agent (the `claude` or `codex` template;
  OpenCode, pi and Prime run in `claude`): on `base` or `interpreter` it is refused with 400 `AGENT_NOT_IN_SANDBOX`. A command
  works on any template.
- Sleep is files only: processes end, the next wake boots fresh.
- A run still going when the next is due makes that one skip; `timeoutSeconds` (default 600, at most
  6 hours) stops a run; five failed runs in a row switch the schedule off (`disabledReason`).
- Prompt schedules need a key with no scopes (403 `ACCOUNT_SCOPE_REQUIRED`), and only whoever
  created one may change or run it (403 `SCHEDULE_CREATOR_ONLY`). At most 50 schedules per account
  (429 `SCHEDULE_LIMIT`). Not on every account yet: 403 `SCHEDULES_NOT_ENABLED`.
- Create the sandbox with `onTimeout: 'pause'` / `on_timeout="pause"`: it is paused, not deleted, at
  the end of its lifetime (5 minutes by default), and sleeps between runs. Without it the sandbox and
  its schedule are deleted then. `timeoutMs: 0` keeps it running, and billed, all the time: a run puts
  back to sleep only a sandbox it woke. The trial has no pause at the end of a lifetime: a trial
  sandbox is deleted within 1 hour.

## Environments

A project's environment is what every sandbox created in it starts with: variables, the agents'
instruction files (a user-level `CLAUDE.md` and `AGENTS.md`) and GitHub access (chosen repositories
cloned into `/workspace/<name>`, with `git` and `gh` signed in). It is set in the dashboard
(Sandboxes → Environment) or with the CLI (`lizard sandbox environments`, `environment-set`,
`environment-instructions`); the SDK uses it.

A project can also hold named environments: other complete sets of variables. Create a sandbox
with one and it gets those variables instead of the default ones (never both); instructions and
GitHub access stay the project's.

```ts
const sandbox = await Sandbox.create('base', { projectId, environment: 'staging' })
```

```python
sandbox = Sandbox.create("base", project_id=project_id, environment="staging")
```

- `envs` passed to `create()` win over the environment's variables.
- An unknown name is refused (`SANDBOX_ENVIRONMENT_NOT_FOUND`); `'default'` is the same as leaving
  it out.
- A change to an environment applies to sandboxes created after it.
- Not on every account yet.

## Desktop (computer use)

The `desktop` template runs a graphical desktop — Xvfb, the Openbox window manager with a top bar and dock, and Chromium on `DISPLAY=:1` — that you can watch in a browser and an agent can drive with screenshots, mouse and keyboard. The desktop is not running when the sandbox boots; `desktop.start()` starts it (about a second) and publishes its stream, sent over WebRTC with noVNC as the fallback. `DISPLAY` is set in the image, so anything you `exec` (for example a Playwright script or `xdotool`) talks to the same screen.

```ts
import { writeFileSync } from 'node:fs'

const sandbox = await Sandbox.create('desktop', { project: 'my-project' })
try {
  const { url, viewOnlyUrl } = await sandbox.desktop.start({ width: 1280, height: 800 })
  console.log('Watch and control:', url) // a credential — see below

  await sandbox.desktop.openUrl('https://example.com')
  await sandbox.desktop.click(640, 400)
  await sandbox.desktop.type('hello world')
  await sandbox.desktop.press('Return')
  writeFileSync('screen.png', await sandbox.desktop.screenshot())
} finally {
  await sandbox.kill()
}
```

```python
from pathlib import Path

with Sandbox.create("desktop", project="my-project") as sandbox:
    info = sandbox.desktop.start(width=1280, height=800)
    print("Watch and control:", info.url)  # a credential -- see below

    sandbox.desktop.open_url("https://example.com")
    sandbox.desktop.click(640, 400)
    sandbox.desktop.type("hello world")
    sandbox.desktop.press("Return")
    Path("screen.png").write_bytes(sandbox.desktop.screenshot())
```

| TypeScript | Python | What it does |
| --- | --- | --- |
| `start({ width?, height? })` | `start(width=, height=)` | Start the desktop (idempotent) and return `{ running, width, height, url, viewOnlyUrl }`. Size is 640–3840 × 480–2160, default 1280×800; a running desktop keeps its size |
| `info()` | `info()` | Same shape, without starting anything |
| `stop()` | `stop()` | Stop the desktop and unpublish the stream |
| `screenshot()` | `screenshot()` | PNG of the whole screen, as `Uint8Array` / `bytes`; the desktop must be running |
| `click(x, y, { button?, double? })` | `click(x, y, button=, double=)` | `button` is `'left'` (default), `'right'` or `'middle'` |
| `moveMouse(x, y)` | `move_mouse(x, y)` | Move the pointer |
| `drag(fromX, fromY, toX, toY)` | `drag(from_x, from_y, to_x, to_y)` | Left-button drag |
| `type(text)` | `type(text)` | Type text into the focused window |
| `press(keys)` | `press(keys)` | xdotool key names or chords: `'Return'`, `'ctrl+l'`, `['ctrl+a', 'Delete']` |
| `scroll(direction, amount = 3)` | `scroll(direction, amount=3)` | `'up'`, `'down'`, `'left'` or `'right'`, in wheel clicks |
| `cursorPosition()` | `cursor_position()` | `{ x, y }` / `(x, y)` |
| `openUrl(url)` | `open_url(url)` | Open a URL in a new Chromium window; returns once Chromium is launched, not when the page has loaded |

Input and screenshots run inside the sandbox with `xdotool` and `scrot` through the normal exec path. Every argument is sent as an argv array and never passes through a shell, so text a model or user asks you to type cannot run commands. `process.exec` / `process.exec_` accept an argv array too, for your own commands.

**Treat both URLs like credentials.** The stream is published on a public hostname, and each URL carries its access token and a password. Anyone with `url` can see and control the desktop, including everything signed in inside it. `viewOnlyUrl` can only watch — the stream server in the sandbox enforces this, not the page — so share that one when someone only needs to look. Do not log either URL. Stopping and restarting the desktop keeps the same URLs; killing the sandbox revokes them.

On any other template the desktop calls fail with HTTP 400 and `code === 'DESKTOP_NOT_SUPPORTED'`. `screenshot()` has the desktop write a PNG to a temporary file in `/tmp`, downloads it with the binary file read, then deletes it, so full-size screenshots are not limited by exec output.

## Errors

Most platform and sandbox methods map HTTP failures to these exported errors. Each carries the HTTP `status` (`status_code` in Python) and, when the API sends one, a machine-readable `code`:

| Error | Meaning |
| --- | --- |
| `PaymentRequiredError` | HTTP 402: the account has to start Pro, start it now, or pay an invoice before it can create anything; see below |
| `AuthenticationError` | HTTP 401 or 403: invalid key or insufficient access |
| `NotFoundError` | HTTP 404: resource missing or no longer available |
| `ConflictError` | HTTP 409: conflicting state, such as a volume name already in use |
| `TimeoutError` | HTTP 408 or 504 |
| `LimitExceededError` | HTTP 429: an account or workspace limit; see below |
| `LizardError` | Other API failures, including unsupported operations |
| `ConfigApplyError` | Platform config saved, but a deploy or restart action failed; inspect `result` before retrying |

When the API sends `{error: "SOME_CODE", message: "..."}`, the sentence becomes the error message and `SOME_CODE` the `code`.

`PaymentRequiredError` has the platform's sentence as its message; show it to the user as is. `code` is `PAYMENT_REQUIRED` (`INSUFFICIENT_CREDITS` from older servers, `UNPAID_INVOICE` when an old invoice blocks a new Pro subscription). `paymentStatus` / `payment_status` says why: `trial_available`, `subscription_required`, `trial_credits_used`, `past_due`, `paused`, or a status of the old prepaid credits (`grace`, `frozen`, `card_required`, `credits_required`). The links are `subscribeUrl`, `billingUrl`, `topupUrl` and `invoiceUrl` (snake_case in Python), and `url` picks the one to open: Start Pro for the first two statuses, the invoice, the Credits page for prepaid credits, otherwise Billing. The user finishes payment in the browser; retry the call after they do.

```ts
try {
  await Sandbox.create('base', { projectId })
} catch (err) {
  if (err instanceof PaymentRequiredError) console.log(`${err.message}\n${err.url}`)
  else throw err
}
```

```python
try:
    Sandbox.create("base", project_id=project_id)
except PaymentRequiredError as err:
    print(err.message, err.url, sep="\n")
```

`LimitExceededError` has the platform's sentence as its message. `code` says which limit: `SANDBOX_LIMIT_REACHED` (the account's sandboxes running at once; `unit` says what `limit` and `running` count, `vcpu` or `sandboxes`, and in vCPU `needed` is what the refused sandbox needs), `SANDBOX_RATE_LIMITED` (the account's starts per minute, hour or day; `retryAfterS` / `retry_after_s` says when to try again), `WORKSPACE_SANDBOX_LIMIT` (the workspace's own cap on running sandboxes; `limit` and `running`), or `WORKSPACE_USAGE_LIMIT` (the workspace's apps and databases use as much CPU or memory as its cap; `usage` and `limits`). See [Workspace limits](platform.md#workspace-limits).

```ts
try {
  await Sandbox.create('base', { projectId })
} catch (err) {
  if (err instanceof LimitExceededError && err.code === 'WORKSPACE_SANDBOX_LIMIT') console.log(`${err.running}/${err.limit} running`)
  else throw err
}
```

Some direct HTTP calls expose native fetch/httpx errors. Local timeouts can also raise native transport errors. `kill()` returns `false` / `False` for an already missing sandbox. Check command exit codes and code execution errors separately from API failures.
