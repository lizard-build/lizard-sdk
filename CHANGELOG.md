# Changelog

This repository ships Lizard SDK as `@lizard-build/sdk` on npm and `lizard-sdk` on PyPI. Both packages share one version number. Every push to `main` publishes a patch release, so most releases change docs or fix one bug. This file lists the changes that matter to code that uses the SDK.

From 1.0.0 the SDK follows [semantic versioning](https://semver.org): a change that breaks a documented method, option or return type ships only in a new major version.

## Unreleased

- Snapshots start at any size: `Sandbox.restore(id, { size })` / `Sandbox.restore(id, size=...)` is new, and `size` on create with `snapshotId` is no longer ignored. A snapshot taken since 2026-11-11 boots at the size asked for (its disk grows, or shrinks if the files fit); an older one keeps its own size. Without `size` nothing changes.
- Account-wide snapshots: a snapshot that restores in any project of any workspace with the same owner, in its own region. `snapshot(name, { accountWide: true })` / `snapshot(name, account_wide=True)` makes one; `Sandbox.setSnapshotAccountWide(id, on)` / `Sandbox.set_snapshot_account_wide(id, on)` turns it on or off for an existing snapshot. `SandboxSnapshot` has `accountWide`. Start one in another project with `Sandbox.restore(id, { projectId })` / `Sandbox.restore(id, project_id=...)`. An account that may not make one gets 403 (`ACCOUNT_SNAPSHOTS_NOT_ALLOWED`). Without `accountWide` nothing changes.
- Python: `lizard.openai_agents`, a sandbox provider for the OpenAI Agents SDK. `LizardSandboxClient` (backend `lizard`), `LizardSandboxClientOptions` (`template`, `size`, `timeout` in seconds; unknown fields refused), `LizardSandboxSession` and `LizardSandboxSessionState` run a `SandboxAgent`'s commands and file tools in a Lizard sandbox, persist the workspace through tar and resume saved runs. PTY, exposed ports, manifest mounts, manifest users and `run_as` are refused. Install with `pip install "lizard-sdk[openai-agents]"` (openai-agents 0.26). The core package does not import openai-agents.
- New: `lizard.integrations.harbor.LizardEnvironment` runs each [Harbor](https://github.com/harbor-framework/harbor) trial (Terminal-Bench and other agent evals) in its own sandbox: `harbor run --env lizard.integrations.harbor:LizardEnvironment`. Install it with `pip install 'lizard-sdk[harbor]'` (Python 3.12+). Tasks run under Docker Compose in the `base` template; the size is the smallest that holds the task unless `--ek size=...` names one. Nothing else in the SDK changes.
- Docs: on the Pro trial, `'large'` and `'big'` fail with HTTP 403 `SANDBOX_SIZE_NOT_ALLOWED` (their vCPU is over the trial's 4 per sandbox), not `TRIAL_SANDBOX_SIZE`; only `'medium'` gets `TRIAL_SANDBOX_SIZE`. No code change.
- `size` accepts `'nano'` (0.5 vCPU / 1 GB, $0.00405/h; `base`, `claude` and `codex` templates only) and `'big'` (16 vCPU / 32 GB, $0.1296/h; paid plans only; `base`, `claude`, `codex`, `interpreter` and `desktop` templates only), in TypeScript and in Python's `Literal`. `SandboxInfo.size` can be either. Nano, Mini and Big take no volume. The trial runs 1 Small, 2 Mini and 2 Nano at a time; Big unlocks after the first payment, like Medium and Large.
- Docs: a paused sandbox costs $0.14 per GB-month of used disk space until it is resumed or deleted, and so does each snapshot until it is deleted (billed since November 11, 2026). Snapshots keep files only. No code change.
- Docs: on the Pro trial a sandbox lives 1 hour at most, then it is deleted. A create or fork with no lifetime (`0`) gets 1 hour; a longer `timeoutMs` / `timeout_ms`, or `setTimeout` / `set_timeout` past 1 hour from creation, fails with `AuthenticationError` (HTTP 403, `code` `TRIAL_SANDBOX_LIFETIME`). Longer lifetimes unlock after the first payment. No code change.
- Docs: the Pro trial runs 1 Small and 2 Mini sandboxes at a time, in US regions only; Medium and Large unlock after the first payment. A second running Small or a third Mini fails with `AuthenticationError` (HTTP 403, `code` `TRIAL_SIZE_RUNNING`). Mini is listed with the other sizes. No code change.
- Snapshots restore only in their own project. `Sandbox.restore` or `Sandbox.create` with a snapshot and any other project fails with 403 (`SNAPSHOT_SCOPE`), and a key limited to a workspace or project sees only the snapshots inside its scope. `snapshot(name, { scope })` / `snapshot(name, scope=...)` still takes `scope` but no longer sends it. `Sandbox.setSnapshotScope` / `set_snapshot_scope` still returns the snapshot but changes nothing. Both are deprecated, as is `SnapshotScope`; the `scope` field stays and is always `'project'`. Code that sets a scope compiles and runs as before.
- Docs: sandbox start limits per tier (per day 100 on the trial, 400 on Pro, 1,000 on Pro 5x, 3,000 on Pro 20x; per minute and per hour too). No code change.
- Pro has three tiers: Pro ($19/month), Pro 5x ($99) and Pro 20x ($499). `billing.subscription()` returns `tier`, `pendingTier` and `tiers` (Python: `tier`, `pending_tier`, `tiers` as `ProTierOption`). `billing.startCheckout({ tier })` opens Checkout for Pro 5x or Pro 20x, and the new `billing.changeTier(tier)` / `change_tier(tier)` moves a paid subscription between tiers. Moving up is charged now, prorated. Moving down starts with the next period.
- Account sandbox limits count vCPU of running sandboxes (Small 2, Medium 4, Large 8). On `SANDBOX_LIMIT_REACHED`, `LimitExceededError` now has `unit` (`vcpu` or `sandboxes`), `needed` (the vCPU the refused sandbox needs) and `tier`. `limit` and `running` are in `unit`, so in vCPU they count vCPU, not sandboxes.
- `Sandbox.create()` with no `region`, volume or snapshot now asks for `us-east-1`. It used to leave the choice to the platform, which also picked `us-east-1`. With a volume or snapshot, the sandbox still starts in their region. If new sandboxes in `us-east-1` are paused (503 `region_unavailable`), the SDK asks once more without a region and the platform picks an open one. A `region` you pass is never swapped for another.

## 1.0.0 (2026-10-27)

First stable release. The API is the same as in 0.1.83: code that runs on 0.1.83 runs on 1.0.0.

- `new Lizard({ project }).create(template)` / `Lizard(project=...).create(template)` and `Sandbox.create(template, { project })` / `Sandbox.create(template, project=...)` send the same request, and both are stable. Every README example now uses the client.
- The PyPI package is marked `Development Status :: 5 - Production/Stable`.

## Before 1.0

Releases 0.1.1 to 0.1.83 came out between June 24 and October 27, 2026. These changed how code calls the SDK:

- **0.1.11 (2026-07-21).** Examples stopped using the template names `node22` and `python312`, which the platform never had. Current templates are `base`, `interpreter` and `desktop`.
- **0.1.18, 0.1.19 (2026-07-23).** `Sandbox.create()` needs a project: `projectId` in TypeScript, `project_id` in Python.
- **0.1.21 (2026-07-27).** New `Lizard` client pinned to one project. The new `project` option takes a project's ID, slug or name; `projectId` / `project_id` still work.
- **0.1.40 (2026-09-29).** The platform API moved to the routes the CLI uses: service config and secrets go through `config:apply`, uploads send a raw tar.gz, and Python metrics take `range` instead of `since` / `until`. See [CLI coverage and migration](docs/cli-parity.md#changes-from-018).
- **0.1.51 (2026-10-05).** `CodeSandbox` starts the `interpreter` template and runs code over `exec`; it no longer expects a server on port 8080, and the `code-interpreter-v1` template is gone. `ProcessInfo.cmd` is a string array, and `fork()` returns a typed `ForkResult` instead of raw JSON.
- **0.1.52 (2026-10-05).** Billing methods follow Lizard Pro. Removed: `purchase`, `autoTopup`, `setAutoTopup`, `runAutoTopup`, `setupPaymentMethod`, `x402Quote`, `paymentStatus` and `payX402`, with their Python twins. Python's `redeem_promo` returns a `PromoRedemption` instead of a dict.
- **0.1.78 (2026-10-21).** Lizard Git serves no git protocol. `cloneUrl` is deprecated and its address answers 410; send changes with `commitFiles`.
