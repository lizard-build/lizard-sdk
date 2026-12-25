import { ConnectionConfig, ConnectionOpts, DEFAULT_SANDBOX_REGION } from '../config'
import { LizardError, handleApiError } from '../errors'
import { requireProjectRef, resolveProjectId } from '../project'

export interface SandboxInfo {
  sandboxId: string
  template: string
  startedAt: string
  endAt: string
  /** Region the sandbox runs in — the volume's region when one is attached. */
  region?: string
  status?: string
  /** The sandbox runtime: `'firecracker'` (a microVM), or `null` when unknown. */
  runtime?: 'firecracker' | 'container' | null
  pauseError?: string | null
  /** Machine size (`'nano' | 'mini' | 'small' | 'medium' | 'large' | 'big'`); may be `null` for a sandbox billed by measured usage. */
  size?: 'nano' | 'mini' | 'small' | 'medium' | 'large' | 'big' | null
  /** Flat hourly price in USD for `size`, billed per second while running; may be `null` when billed by measured usage. */
  pricePerHour?: number | null
  /** `false` when the sandbox was created with `internetAccess: false`; absent from older servers. */
  internetAccess?: boolean
  /** With no internet: what is still reachable (`allowedHosts` at create); `[]` for none. */
  allowedHosts?: string[]
  /** What the end of the lifetime does: `'delete'` or `'pause'` (see {@link SandboxOpts.onTimeout}); absent from older servers. */
  onTimeout?: 'delete' | 'pause'
  /** Paused (files only) once idle this long, see {@link SandboxOpts.idleTimeoutMs}; `null` or absent: never. */
  idleTimeoutMs?: number | null
  cpus?: number
  memoryMb?: number
  metadata?: Record<string, string>
}

/** A sandbox port published on a public HTTPS hostname. See {@link Sandbox.exposePort}. */
/** Memory pauses are off: every pause keeps files only. These are accepted so older callers compile, and ignored. */
export interface PauseOpts {
  /** @deprecated Every pause is files only. Ignored. */
  fast?: boolean
  /** @deprecated Memory pauses are off. Ignored. */
  full?: boolean
  /** @deprecated Memory pauses are off. Ignored. */
  memory?: boolean
}

export interface ExposedPort {
  /** Hostname without a scheme, e.g. `abc-3000.sandbox.eu-west-lim-a.onlizard.com`. */
  hostname: string
  /** A browser URL that carries the access token (`?lizard_token=...`). */
  url: string
  port: number
  /**
   * The port is private: every request needs this token, either as the
   * `X-Lizard-Access-Token` header or once as `?lizard_token=` (a browser then gets a cookie).
   */
  accessToken: string
}

export interface SandboxOpts extends ConnectionOpts {
  /**
   * The project this sandbox belongs to — its ID, slug, or name. Required:
   * a sandbox must be attributed to a project so its usage is billed there —
   * a flat hourly price per {@link SandboxOpts.size}, charged per second while
   * it runs (attached volumes bill separately). Prefer the {@link Lizard} client, which pins a project
   * for you. Ignored when {@link SandboxOpts.projectId} is set.
   */
  project?: string
  /** Exact project ID — skips resolving {@link SandboxOpts.project}. */
  projectId?: string
  template?: string
  /**
   * Create from a private saved snapshot. The project must be the snapshot's own, or, for an
   * account-wide snapshot, any project of a workspace with the same owner. The sandbox
   * runs at the snapshot's size unless `size` names another: a snapshot taken since 2026-11-11
   * starts at any size (billed flat at that size); an older one keeps its own size.
   */
  snapshotId?: string
  /**
   * Machine size, billed flat per hour (per second of running time):
   * - `'nano'`   — 0.5 vCPU / 1 GB, $0.00405/h (one vCPU held to half a core; `base`, `claude`
   *   and `codex` templates only)
   * - `'mini'`   — 1 vCPU / 2 GB, $0.0081/h (`base`, `claude`, `codex` and `interpreter`
   *   templates only)
   * - `'small'`  — 2 vCPU / 4 GB, $0.0162/h
   * - `'medium'` — 4 vCPU / 8 GB, $0.0324/h (default)
   * - `'large'`  — 8 vCPU / 16 GB, $0.0648/h
   * - `'big'`    — 16 vCPU / 32 GB, $0.1296/h (paid plans only; `base`, `claude`, `codex`,
   *   `interpreter` and `desktop` templates only)
   *
   * Nano, Mini and Big take no volume; with one, or with another template, they get a 400
   * `SANDBOX_SIZE_NOT_ALLOWED`.
   *
   * The Pro trial runs 1 Small, 2 Mini and 2 Nano at a time, in US regions only (no size =
   * `'small'` there); Medium, Large and Big unlock after the first payment. Until then
   * `'medium'` throws `AuthenticationError` (HTTP 403, `code` `TRIAL_SANDBOX_SIZE`), `'large'`
   * or `'big'` the same with `SANDBOX_SIZE_NOT_ALLOWED`, another region `TRIAL_SANDBOX_REGION`,
   * and a second Small or a third Mini or Nano `TRIAL_SIZE_RUNNING` (pause or delete one first). Trial sandboxes are deleted 1 hour after they start at the
   * latest (see {@link SandboxOpts.timeoutMs}).
   *
   * CPU/RAM are included; running time includes idle time. Sandbox egress includes 2 TB per
   * account over a rolling 30 days: https://lizard.build/docs/platform/limits/#sandbox-egress
   * A successful pause stops compute charges. A paused sandbox costs $0.14 per GB-month of used
   * disk space until you resume or delete it, and so does each snapshot until you delete it.
   * Persistent Volumes bill separately.
   * Ignored with {@link SandboxOpts.snapshotId}.
   */
  size?: 'nano' | 'mini' | 'small' | 'medium' | 'large' | 'big'
  /** Your own key/value labels for the sandbox, returned by `getInfo()` and `list()`. */
  metadata?: Record<string, string>
  /** Environment variables set in the sandbox, visible to every command it runs. */
  envs?: Record<string, string>
  /**
   * `false`: no internet for the sandbox's whole life, its resumes and forks included (no
   * outbound TCP, UDP, DNS or ping) and no public ports (`exposePort` is refused); commands
   * and files still work. Set at
   * create only. Default `true`. Not available with a container volume or snapshot.
   */
  internetAccess?: boolean
  /**
   * With no internet, these stay reachable: a host name (`'pypi.org'`, or `'*.pythonhosted.org'`
   * for its subdomains) on ports 80 and 443, or an IPv4 address or range (`'140.82.112.0/20'`)
   * on every port. Implies `internetAccess: false`. Up to 50. With a host name in the list DNS
   * (8.8.8.8) is open too so names resolve; a list of addresses only keeps DNS closed.
   */
  allowedHosts?: string[]
  /**
   * Sandbox lifetime in milliseconds (default 300,000 = 5 minutes; `0` = no deadline). On the
   * Pro trial a sandbox lives 1 hour at most, then it is deleted: `0` gets 1 hour, and more
   * than 3,600,000 throws `AuthenticationError` (HTTP 403, `code` `TRIAL_SANDBOX_LIFETIME`).
   * Longer lifetimes unlock after the first payment.
   */
  timeoutMs?: number
  /**
   * What the end of the lifetime does. `'delete'` (default): the sandbox is deleted with its
   * files. `'pause'`: it is paused instead, files only, like {@link Sandbox.pause} (compute
   * billing stops, files and id stay); a resume runs with no lifetime until you set one with
   * {@link Sandbox.setTimeout}. A safety net for a long-lived sandbox: keep moving the lifetime
   * forward while it is in use. Firecracker sandboxes only (otherwise HTTP 400, `code`
   * `ON_TIMEOUT_PAUSE_UNSUPPORTED`); not on the Pro trial (HTTP 403, `TRIAL_ON_TIMEOUT_PAUSE`).
   */
  onTimeout?: 'delete' | 'pause'
  /**
   * Pause the sandbox, files only like {@link Sandbox.pause}, once it has been idle this long:
   * 60_000 (1 minute) to 604_800_000 (7 days). Off by default. Idle means, the whole time: almost
   * no CPU (under 0.1 vCPU), almost nothing sent (under 2 KB/s) and no calls on the sandbox
   * through the API (commands, files, processes...; reading its info does not count). A resume
   * starts the clock again. Running programs stop at the pause, so it suits sandboxes driven from
   * outside. Change it later with {@link Sandbox.setIdleTimeout}. Firecracker sandboxes only (HTTP 400, `code` `IDLE_PAUSE_UNSUPPORTED`); not every account has it yet (HTTP 403, `IDLE_PAUSE_UNAVAILABLE`).
   */
  idleTimeoutMs?: number
  /**
   * Region to run the sandbox in, e.g. `'us-east-1'`.
   *
   * Leave it unset when attaching a volume: a volume is node-local, so the server
   * places the sandbox in the volume's own region. Setting it to a region the volume
   * is not in is rejected with a 400 rather than silently moved — that combination
   * cannot be satisfied.
   *
   * Defaults to `'us-east-1'`, or to the volume's or snapshot's region when one is given.
   */
  region?: string
  /** Attach a persistent volume by id, mounted at `/workspace`. */
  volumeId?: string
  /**
   * Attach a persistent volume by name, mounted at `/workspace`. A volume's name is its
   * key inside a project, so this is usually what you want — see {@link Volume}.
   * Requires the sandbox's project to be given as an exact `projectId`.
   */
  volumeName?: string
  /**
   * Any non-empty value asks the server to give the sandbox a key of its own, so `lizard`
   * works inside it. The CLI is preinstalled in every template.
   *
   * The value itself is not checked or used, and it is never written into the sandbox: the
   * request's own authentication proves you asked. The sandbox gets a fresh key, scoped to
   * its project (to its workspace when it has no project), that is deleted with the sandbox.
   *
   * SECURITY: anything running in the sandbox can read that key, and sandboxes run
   * untrusted code. It reaches only the sandbox's project, and only while the sandbox exists.
   *
   * @example
   * ```ts
   * const sandbox = await Sandbox.create('codex', {
   *   projectId: 'proj_123',
   *   lizardToken: 'yes', // any value: the sandbox gets its own project-scoped key
   * })
   * await sandbox.process.exec('lizard volume list')
   * ```
   */
  lizardToken?: string
  /**
   * Start with the variables of one of the project's named sandbox environments (dashboard:
   * Sandboxes → Environment; CLI: `lizard sandbox environments`) instead of its default ones.
   * The environment's name. `envs` given here still win over it. An unknown name is refused.
   */
  environment?: string
}

/** The platform's answer for a region that takes no new sandboxes for now. Reads a clone. */
async function regionUnavailable(res: Response): Promise<boolean> {
  try {
    const body = await res.clone().json() as { code?: unknown }
    return body?.code === 'region_unavailable'
  } catch {
    return false
  }
}

/**
 * Low-level HTTP client for the Lizard sandbox API.
 * Extended by the `Sandbox` class — you typically don't use this directly.
 */
export class SandboxClient {
  protected static async createSandbox(
    template: string,
    timeoutMs: number,
    opts?: SandboxOpts
  ): Promise<{ sandboxId: string }> {
    // A sandbox must belong to a project — billing is metered per project. The
    // API rejects project-less creates with 400 PROJECT_REQUIRED; checking here
    // first reports the missing project before the missing API key.
    const ref = requireProjectRef(opts)
    const config = new ConnectionConfig(opts)
    const projectId = ref.projectId ?? (await resolveProjectId(ref.project!, config))
    // No region: us-east-1. A volume or a snapshot exists in one region only, so with either
    // the server places the sandbox there instead.
    const defaultRegion = !opts?.region && !opts?.volumeId && !opts?.volumeName && !opts?.snapshotId
    const post = (region: string | undefined) => fetch(`${config.apiUrl}/api/sandboxes`, {
      redirect: 'error',
      method: 'POST',
      headers: config.headers,
      body: JSON.stringify({
        template,
        snapshotId: opts?.snapshotId,
        size: opts?.size,
        timeoutMs,
        ...(opts?.onTimeout ? { onTimeout: opts.onTimeout } : {}),
        ...(opts?.idleTimeoutMs ? { idleTimeoutMs: opts.idleTimeoutMs } : {}),
        projectId,
        metadata: opts?.metadata,
        envs: opts?.envs,
        region,
        volumeId: opts?.volumeId,
        volumeName: opts?.volumeName,
        lizardToken: opts?.lizardToken,
        ...(opts?.environment ? { environment: opts.environment } : {}),
        // Sent only when asked: every other create stays what it was.
        ...(opts?.internetAccess === false || opts?.allowedHosts?.length ? { internetAccess: false } : {}),
        ...(opts?.allowedHosts?.length ? { allowedHosts: opts.allowedHosts } : {}),
      }),
    })
    let res = await post(opts?.region || (defaultRegion ? DEFAULT_SANDBOX_REGION : undefined))
    // New sandboxes paused in the default region: ask again without one, and the platform
    // picks an open region. A region the caller named is never swapped for another.
    if (defaultRegion && res.status === 503 && (await regionUnavailable(res))) res = await post(undefined)
    if (!res.ok) await handleApiError(res)
    const created = (await res.json()) as { sandboxId: string; internetAccess?: boolean; allowedHosts?: string[] }
    // A server that predates the option ignores it and starts a sandbox WITH internet: asked
    // for none, anything but an explicit false is deleted, never handed over.
    // An older server ignores allowedHosts: that sandbox would have no internet at all, not what was asked.
    if (opts?.allowedHosts?.length && !Array.isArray(created.allowedHosts)) {
      await this.killSandbox(created.sandboxId, opts).catch(() => {})
      throw new LizardError('This server does not support allowedHosts yet; the sandbox it started was deleted')
    }
    if ((opts?.internetAccess === false || opts?.allowedHosts?.length) && created.internetAccess !== false) {
      await this.killSandbox(created.sandboxId, opts).catch(() => {})
      throw new LizardError("This server does not support internetAccess: false yet; the sandbox it started had internet and was deleted")
    }
    return created
  }

  protected static async killSandbox(sandboxId: string, opts?: ConnectionOpts): Promise<boolean> {
    const config = new ConnectionConfig(opts)
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}`, {
      redirect: 'error',
      method: 'DELETE',
      headers: config.headers,
    })
    if (res.status === 404) return false
    if (!res.ok) await handleApiError(res)
    return true
  }

  protected static async pauseSandbox(sandboxId: string, opts?: ConnectionOpts & PauseOpts): Promise<boolean> {
    const config = new ConnectionConfig(opts)
    // Memory pauses are off: no choice is sent, so the platform's default (files only) applies.
    // fast/full/memory are still accepted (deprecated) so older callers compile, and ignored.
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}/pause`, {
      redirect: 'error',
      method: 'POST',
      headers: config.headers,
    })
    if (res.status === 404) return false
    if (!res.ok) await handleApiError(res)
    return true
  }

  protected static async resumeSandbox(sandboxId: string, opts?: ConnectionOpts): Promise<boolean> {
    const config = new ConnectionConfig(opts)
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}/resume`, {
      redirect: 'error',
      method: 'POST',
      headers: config.headers,
    })
    if (res.status === 404) return false
    if (!res.ok) await handleApiError(res)
    return true
  }

  protected static async listSandboxes(opts?: ConnectionOpts & { projectId?: string }): Promise<SandboxInfo[]> {
    const config = new ConnectionConfig(opts)
    const path = opts?.projectId ? `/api/projects/${encodeURIComponent(opts.projectId)}/sandboxes` : '/api/sandboxes'
    const res = await fetch(`${config.apiUrl}${path}`, {
      redirect: 'error',
      headers: config.headers,
    })
    if (!res.ok) await handleApiError(res)
    return res.json() as Promise<SandboxInfo[]>
  }

  protected static async getSandboxInfo(sandboxId: string, opts?: ConnectionOpts): Promise<SandboxInfo> {
    const config = new ConnectionConfig(opts)
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}`, {
      redirect: 'error',
      headers: config.headers,
    })
    if (!res.ok) await handleApiError(res)
    return res.json() as Promise<SandboxInfo>
  }

  protected static async setTimeoutSandbox(sandboxId: string, timeoutMs: number, opts?: ConnectionOpts & { onTimeout?: 'delete' | 'pause' }): Promise<void> {
    const config = new ConnectionConfig(opts)
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}/timeout`, {
      redirect: 'error',
      method: 'POST',
      headers: config.headers,
      body: JSON.stringify({ timeoutMs, ...(opts?.onTimeout ? { onTimeout: opts.onTimeout } : {}) }),
    })
    if (!res.ok) await handleApiError(res)
  }

  protected static async setIdleTimeoutSandbox(sandboxId: string, idleTimeoutMs: number | null, opts?: ConnectionOpts): Promise<void> {
    const config = new ConnectionConfig(opts)
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}/idle-timeout`, {
      redirect: 'error',
      method: 'POST',
      headers: config.headers,
      body: JSON.stringify({ idleTimeoutMs: idleTimeoutMs || null }),
    })
    if (!res.ok) await handleApiError(res)
  }

  protected static async exposeSandboxPort(
    sandboxId: string,
    port: number,
    opts?: ConnectionOpts
  ): Promise<ExposedPort> {
    const config = new ConnectionConfig(opts)
    const res = await fetch(`${config.apiUrl}/api/sandboxes/${encodeURIComponent(sandboxId)}/expose/${encodeURIComponent(port)}`, {
      redirect: 'error',
      method: 'POST',
      headers: config.headers,
    })
    if (!res.ok) await handleApiError(res)
    return res.json() as Promise<ExposedPort>
  }
}
