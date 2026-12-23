# Lizard SDK for Python

Lizard (lizard.build) provides cloud sandboxes for AI agents and code execution. Lizard SDK is the official Python client for creating and controlling Lizard Sandboxes.

Run AI-generated Python in a stateful code interpreter, execute shell commands, read and write files, or control a browser and desktop. Each sandbox runs as a Firecracker microVM with its own kernel.

## Use cases

- Execute AI-generated code with a [stateful Python code interpreter](https://lizard.build/docs/sandboxes/code-interpreter/).
- Run coding agents such as [Claude Code](https://lizard.build/docs/sandboxes/guides/claude-code/) in a cloud sandbox.
- Give an [OpenAI Agents SDK](#openai-agents-sdk) `SandboxAgent` a Lizard sandbox for its shell and file tools.
- Automate a browser or desktop with [screenshots, clicks and keyboard input](https://github.com/lizard-build/lizard-sdk/blob/main/docs/sandboxes.md#desktop-computer-use).
- Open an agent's dev server through a [private preview URL](https://lizard.build/docs/sandboxes/preview-urls/).

## Install

Requires Python 3.10+. The Python client is synchronous.

```sh
pip install lizard-sdk
```

Start with Lizard Pro or its trial; see [billing and trial terms](https://lizard.build/docs/platform/billing/). Create an API key and project at [lizard.build](https://lizard.build), then set:

```sh
export LIZARD_API_KEY="your-api-key"
```

## Create a sandbox

Save this as `quickstart.py`. Replace `my-project` with your project's ID, slug or unique name, then run `python quickstart.py`.

```python
from lizard import Lizard

lizard = Lizard(project="my-project")

with lizard.create("base", timeout_ms=300_000) as sandbox:
    sandbox.fs.write("/tmp/hello.txt", "Hello from Lizard!")
    result = sandbox.process.exec_("cat /tmp/hello.txt")
    if result.exit_code != 0:
        raise RuntimeError(result.stderr)
    print(result.stdout)
```

The context manager kills the sandbox when the block ends, including when it raises an error. If you create a sandbox without `with`, call `sandbox.kill()` in a `finally` block.

## Run code with state (CodeSandbox)

`CodeSandbox` boots the `interpreter` template and runs Python in a persistent Jupyter kernel inside the sandbox: variables survive between calls, the value of the last expression and matplotlib charts come back in `results`, and exceptions in `error`.

```python
from lizard import CodeSandbox

with CodeSandbox.create(project="my-project", timeout_ms=300_000) as sandbox:
    setup = sandbox.run_code("x = 21")
    if setup.error:
        raise RuntimeError(f"{setup.error.name}: {setup.error.message}")
    run = sandbox.run_code("x * 2")
    if run.error:
        raise RuntimeError(f"{run.error.name}: {run.error.message}")
    print(run.results[0].data)  # "42"
```

`language="bash"` and `language="javascript"` (the `interpreter` template ships Node 22) run each call as a fresh process with no shared state. See the [code interpreter guide](https://lizard.build/docs/sandboxes/code-interpreter/).

## Account, pricing and machine size

Lizard Pro costs $19 a month, taxes included, with $19 of usage each month. Unused usage does not carry over. Usage above that amount is pay as you go at the published rates. New accounts can start a 7-day trial with $5 of usage; a card is required, and nothing is charged until the trial ends. If trial usage runs out, workloads pause until Pro starts. Pro 5x ($99 a month with $99 of usage), Pro 10x ($199 with $199) and Pro 25x ($499 with $499) work the same way, run more Sandboxes at once, allow Persistent Volumes of up to 1 TB and have no trial. Sandbox limits count vCPU of running sandboxes: Pro runs up to 60 vCPU at once (100 Nano, 60 Mini or 30 Small, or a mix), Pro 5x 330 vCPU or 500 Nano, Pro 10x 660 vCPU or 1,000 Nano, and Pro 25x 1,800 vCPU or 2,500 Nano. The trial counts by size instead: 1 Small, 2 Mini and 2 Nano at a time. Sandbox starts are limited only on the trial (6 a minute, 30 an hour, 100 a day, and 50 Small, 100 Mini and 100 Nano in all, forks counted and resumes not; past the total, 403 `TRIAL_STARTS_USED`); Pro, Pro 5x, Pro 10x and Pro 25x have unlimited starts. Past one, `LimitExceededError` has `code` `SANDBOX_RATE_LIMITED` and `retryAfterS`. See the current [billing and trial terms](https://lizard.build/docs/platform/billing/).

Sandbox rates below were checked on October 23, 2026. See [current sizes and prices](https://lizard.build/docs/platform/limits/#sandbox-sizes) before estimating costs.

Sandboxes come in six sizes: `nano` (0.5 vCPU / 1 GB, $0.00405/h; one vCPU held to half a core; `base`, `claude` and `codex` templates only), `mini` (1 vCPU / 2 GB, $0.0081/h; `base`, `claude`, `codex` and `interpreter` templates only), `small` (2 vCPU / 4 GB, $0.0162/h), `medium` (4 vCPU / 8 GB, $0.0324/h, the default), `large` (8 vCPU / 16 GB, $0.0648/h) and `big` (16 vCPU / 32 GB, $0.1296/h; paid plans only; `base`, `claude`, `codex`, `interpreter` and `desktop` templates only). Nano, Mini and Big take no volume. The Pro trial runs 1 Small, 2 Mini and 2 Nano at a time, in US regions only (no size = `small` there), and each trial sandbox is deleted 1 hour after it starts at the latest (a longer lifetime fails with 403 `TRIAL_SANDBOX_LIFETIME`); Medium, Large, Big and longer lifetimes unlock after the first payment. Billing is flat by size, per second while the sandbox runs, including idle time. CPU and RAM are included. The sandbox egress allowance is [2 TB per account over a rolling 30 days](https://lizard.build/docs/platform/limits/#sandbox-egress), with no separate per-GB charge. A successful pause stops compute charges. A paused sandbox costs $0.14 per GB-month of used disk space until you resume or delete it, and so does each snapshot until you delete it. Persistent Volumes bill separately, including while paused.

```python
with lizard.create("base", size="large") as sandbox:
    result = sandbox.process.exec_("python -c 'print(2 ** 10)'")
    if result.exit_code != 0:
        raise RuntimeError(result.stderr)
    print(result.stdout)
```

## Stream command output

Inside the `with` block in the first sandbox example:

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

## Desktop (computer use)

The `desktop` template runs an Openbox desktop with Chromium, streamed to a browser over WebRTC (with noVNC as the fallback). You can watch it, and an agent can drive it:

```python
from lizard import Lizard

lizard = Lizard(project="my-project")

with lizard.create("desktop") as sandbox:
    info = sandbox.desktop.start()  # open info.url in a browser
    sandbox.desktop.open_url("https://example.com")
    sandbox.desktop.click(640, 400)
    sandbox.desktop.type("hello")
    sandbox.desktop.press("Return")
    png: bytes = sandbox.desktop.screenshot()
```

Treat `info.url` like a credential: anyone with it can see and control the desktop. Share `info.view_only_url` when someone only needs to watch. See the [desktop guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/sandboxes.md#desktop-computer-use).

## Browsers

Lizard Browsers are Chrome browsers in the cloud that you drive over the Chrome DevTools Protocol, with a residential proxy in a chosen country or city (or your own proxy), saved profiles and CAPTCHA solving. Not every account has them yet; until yours does, the calls raise `NotFoundError`.

```python
from lizard import Lizard
from playwright.sync_api import sync_playwright

lizard = Lizard(project="my-project")

# Returns once Chrome runs; leaving the block stops the browser and saves its profile.
with lizard.browsers.create(country="us", profile="new") as browser, sync_playwright() as p:
    chrome = p.chromium.connect_over_cdp(browser.cdp_url)
    context = chrome.contexts[0]
    page = context.pages[0] if context.pages else context.new_page()
    page.goto("https://example.com")
    print(page.title(), browser.profile_name)
```

`profile="new"` makes a profile with a random name; pass that name (or a `bprof_...` id) later to come back with the same cookies and logins. `lizard.browsers.profiles` creates, lists, renames and deletes profiles. `cdp_url`, `live_url` and `desktop_url` carry access tokens: do not log them (`repr()` leaves them out). A running browser can also change its proxy (`rotate_proxy()`, `set_proxy()`), list and fetch its downloads and take uploads for file inputs. See the [browsers guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/browsers.md).

## Run Python

Run Python with the `interpreter` template. Each process command starts a separate Python process, so Python variables do not survive between calls; use `CodeSandbox` when they should.

```python
from lizard import Lizard

lizard = Lizard(project="my-project")

sandbox = lizard.create("interpreter", timeout_ms=300_000)
try:
    result = sandbox.process.exec_("python -c 'print(2 ** 10)'")
    if result.exit_code != 0:
        raise RuntimeError(result.stderr)
    print(result.stdout, result.stderr, result.exit_code)
finally:
    sandbox.kill()
```

To keep state between calls, use `CodeSandbox.run_code()`. See the [code execution reference](https://github.com/lizard-build/lizard-sdk/blob/main/docs/sandboxes.md#run-code-codesandbox).

## OpenAI Agents SDK

`lizard.openai_agents` makes Lizard Sandboxes a sandbox provider for the [OpenAI Agents SDK](https://github.com/openai/openai-agents-python). A `SandboxAgent` runs its shell and file tools in a Lizard sandbox, a Firecracker microVM with its own kernel. The runner creates the sandbox when the run starts and deletes it when the run ends.

```sh
pip install "lizard-sdk[openai-agents]"
export LIZARD_API_KEY="your-api-key" LIZARD_PROJECT="my-project" OPENAI_API_KEY="your-openai-key"
```

```python
import asyncio
from agents import RunConfig, Runner
from agents.sandbox import SandboxAgent, SandboxRunConfig
from agents.sandbox.capabilities import Shell
from lizard.openai_agents import LizardSandboxClient, LizardSandboxClientOptions

agent = SandboxAgent(name="Coder", instructions="Answer with the shell.", capabilities=[Shell()])
run_config = RunConfig(
    sandbox=SandboxRunConfig(
        client=LizardSandboxClient(),
        options=LizardSandboxClientOptions(template="base", size="small"),
    ),
)
result = asyncio.run(Runner.run(agent, "Which Linux kernel runs here?", run_config=run_config))
print(result.final_output)
```

`LizardSandboxClientOptions` takes `template` (default `base`), `size` and `timeout`, the sandbox lifetime in seconds (default 3600). `size="small"` is 2 vCPU and 4 GB at $0.0162/h, billed per second while the sandbox runs; with no size the platform default applies, which is Medium after the first payment. On the Pro trial a sandbox lives 1 hour at most. Unknown options are refused.

The API key stays on `LizardSandboxClient` (`api_key=` or `LIZARD_API_KEY`): options and saved session state never hold it. `project=` or `LIZARD_PROJECT` names the project the sandboxes belong to.

Supported: commands, file reads and writes, workspace snapshots through tar, and resuming a saved run. On resume the client reattaches to the same sandbox while it runs; a paused sandbox is resumed with its files (processes end), and a deleted one is replaced by a new sandbox with the same options. Commands run as root, each for 600 seconds at most. Refused with a `ConfigurationError`: PTY sessions, exposed ports, manifest mounts, manifest users and groups, and `run_as`. Tested with openai-agents 0.26.

## Run Harbor evals (Terminal-Bench)

[Harbor](https://github.com/harbor-framework/harbor) runs agent evaluations such as Terminal-Bench. `lizard.integrations.harbor.LizardEnvironment` runs each Harbor trial in its own Lizard sandbox. Harbor needs Python 3.12 or newer.

```sh
pip install 'lizard-sdk[harbor]'
export LIZARD_API_KEY="your-api-key" LIZARD_PROJECT="my-project"
harbor run -d terminal-bench@2.0 -a oracle -n 1 \
  --env lizard.integrations.harbor:LizardEnvironment --ek size=small
```

- Every task runs under Docker Compose inside the sandbox; the `base` template ships Docker Engine and Compose. Dockerfile, prebuilt `docker_image` and Compose tasks all work.
- With no `size`, the sandbox is the smallest of `mini`, `small`, `medium` and `large` that holds the task's `cpus`, `memory_mb` and `storage_mb`. `--ek size=small` picks Small: 2 vCPU, 4 GB, 20 GB disk, $0.0162 per hour, billed per second. `big` is used only when you name it.
- `--ek timeout_sec=7200` sets the sandbox lifetime (default 3,600). The sandbox is deleted when the trial ends, when its start fails, and when its lifetime runs out.
- Commands run as jobs inside the sandbox, so one can run longer than an API request (10 minutes at most). Output over the 512 KiB per-stream limit is read back from files, not cut off.
- Networking is public only: a task that asks for `no-network` or an allowlist is refused before any sandbox starts.
- On the 7-day trial, 1 Small and 2 Mini sandboxes run at a time and each one is deleted 1 hour after it starts, so keep `-n 1` (or `-n 2` with Mini) and `timeout_sec` at 3,600 or less. Pro runs 60 vCPU at once, for example 30 Small trials in parallel, and allows longer lifetimes.
- Other options, each as `--ek key=value`: `project`, `api_key`, `region`, `api_url`.

## Configuration

The SDK reads `LIZARD_API_KEY` and, optionally, `LIZARD_API_URL` (default: `https://lizard.build`). You can also pass `api_key` and `api_url` to the constructor or static sandbox methods. With neither a key passed nor `LIZARD_API_KEY` set, it uses the sign-in of the `lizard` CLI (`lizard login`, saved in `~/.lizard/config.json`), so a machine where the CLI is signed in needs no separate key.

Lizard Git (`lizard.git`: repositories, pull requests, CI and the rest) reads `LIZARD_GIT_URL` (default `https://lizard.build/git`) and needs a key with no scopes. See the [Lizard Git guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/platform.md#lizard-git).

Pass `timeout_ms` to `create()` to set the sandbox lifetime. The default is five minutes. On the Pro trial a sandbox lives 1 hour at most (`0` gets 1 hour; longer fails with 403 `TRIAL_SANDBOX_LIFETIME`). `timeout_ms` on `process.exec_()` or `run_code()` controls that call, not the sandbox lifetime.

## Runtime limits

Lizard Sandboxes run as Firecracker microVMs, each with its own kernel. Use Persistent Volumes mounted at `/workspace` to keep files after a sandbox ends. `pause()`/`resume()` keep files (processes end, the resume boots fresh); `snapshot()` is ready in about 2 s and `Sandbox.restore()` starts a copy in about 0.4 s; `fork()` copies a running sandbox's files into new sandboxes that boot fresh (no memory or running processes), and the source keeps running. File watching and sandbox log streaming are not available yet. Volumes can grow but not shrink, and a sandbox with a volume attached cannot be forked. See the [snapshot guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/sandboxes.md#pause-resume-snapshots-and-fork).

`get_host()` returns a hostname without `https://`; the port is private, so send `sandbox.access_token` as the `X-Lizard-Access-Token` header (or use `expose_port()`, which also returns a browser `url` carrying the token). File writes accept text or bytes (binary is sent exactly); `read_bytes()` supports binary downloads.

## Current command and lifetime limits

Command results contain stdout, stderr, and the exit code. Command timeouts are limited to 1–600 seconds. The command options `envs`, `workdir` and `user` apply to that command; create-time `envs` apply to every command, and create-time `metadata` is returned by `get_info()`.

The SDK and CLI default to a five-minute lifetime. The raw API and dashboard default to no expiration. Set an explicit lifetime: `timeout_ms=0` at creation disables expiration; a positive value sets a deadline. `set_timeout()` accepts 1000–2147483647 ms, not zero. Commands do not reset the deadline. This is not an idle timer. By default the end of the lifetime deletes the sandbox; `on_timeout="pause"` (on `create()`, `restore()` and `set_timeout(ms, on_timeout=...)`) pauses it instead, files only, like `pause()`, and a resume runs with no lifetime until `set_timeout()` sets one. Keep moving the lifetime forward while the sandbox is in use and it is paused, not deleted, if that stops. Firecracker sandboxes only; not on the Pro trial (403 `TRIAL_ON_TIMEOUT_PAUSE`). For an idle timer, pass `idle_timeout_ms` (1 minute to 7 days) to `create()` or call `set_idle_timeout(ms)` (`None` = never): the sandbox is paused, files only, once it has been idle that long (Firecracker only; not every account has it yet, 403 `IDLE_PAUSE_UNAVAILABLE`).

## Versions and API stability

Lizard SDK follows [semantic versioning](https://semver.org) from 1.0.0. A change that breaks a documented method, option or return type ships only in a new major version. New features come in minor versions, fixes in patch versions. The npm and PyPI packages share one version number. The [changelog](https://github.com/lizard-build/lizard-sdk/blob/main/CHANGELOG.md) lists what changed, including the API changes made before 1.0.

There are two ways to create a sandbox, and both are stable: `Lizard(project=...).create(template)` and `Sandbox.create(template, project=...)`. The client passes its project to `Sandbox.create()`, so both send the same request. The examples use the client because it also reaches volumes and the platform API. `CodeSandbox.create(project=...)` takes the project the same way as `Sandbox.create()`.

Platform facts such as prices, limits and templates can change without a new SDK version. See [current limits](https://lizard.build/docs/sandboxes/).

## Other SDK capabilities

The SDK also manages apps, Managed Postgres, Managed Redis, Managed Object Storage and projects. See the [platform guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/platform.md).

## Learn more

- [Sandboxes overview and current limits](https://lizard.build/docs/sandboxes/)
- [Sandboxes quickstart](https://lizard.build/docs/sandboxes/quickstart/)
- [Billing and trial terms](https://lizard.build/docs/platform/billing/)
- [Sandbox reference](https://github.com/lizard-build/lizard-sdk/blob/main/docs/sandboxes.md)
- [Browsers guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/browsers.md)
- [Platform guide](https://github.com/lizard-build/lizard-sdk/blob/main/docs/platform.md)
- [CLI coverage and migration](https://github.com/lizard-build/lizard-sdk/blob/main/docs/cli-parity.md)
- [Changelog](https://github.com/lizard-build/lizard-sdk/blob/main/CHANGELOG.md)
- [Source and issues](https://github.com/lizard-build/lizard-sdk)

[Apache-2.0](https://github.com/lizard-build/lizard-sdk/blob/main/LICENSE)
