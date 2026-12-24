import { StorageAPI } from './platform/storage'
import { GitHubAPI } from './platform/github'
import { GitHubActionsAPI } from './platform/github-actions'
import { GitAPI } from './platform/git'
import { ConnectionConfig, type ConnectionOpts } from './config'
import { LizardError } from './errors'
import { resolveProjectId } from './project'
import { Sandbox } from './sandbox'
import type { SandboxInfo, SandboxOpts } from './sandbox/client'
import { PlatformClient } from './platform/client'
import { ProjectsAPI } from './platform/projects'
import { ServicesAPI } from './platform/services'
import { AddonsAPI } from './platform/addons'
import { SecretsAPI } from './platform/secrets'
import { DomainsAPI } from './platform/domains'
import { MetricsAPI } from './platform/metrics'
import { WorkspacesAPI } from './platform/workspaces'
import { ApiKeysAPI } from './platform/api-keys'
import { RegionsAPI } from './platform/regions'
import { BillingAPI } from './platform/billing'
import { BrowsersAPI } from './platform/browsers'
import { Volume } from './volume'
import type { CreateVolumeOpts, VolumeInfo } from './volume'
import { SharedVolume } from './shared-volume'
import type { AttachSharedVolumeOpts, CreateSharedVolumeOpts, SharedVolumeAttachment, SharedVolumeInfo } from './shared-volume'

export interface LizardOpts extends ConnectionOpts {
  /**
   * The project every sandbox created through this client belongs to — its ID,
   * slug, or name. Required for sandbox operations; optional for platform
   * management (projects, services, addons, etc.).
   */
  project?: string
  /** Lizard Git's address. Defaults to `LIZARD_GIT_URL`, then https://lizard.build/git. */
  gitUrl?: string
}

/**
 * The Lizard client — entry point for sandboxes and platform management.
 *
 * @example Sandbox usage (backward-compatible)
 * ```ts
 * const lizard = new Lizard({ project: 'my-project' })
 * const sandbox = await lizard.create('base')
 * await sandbox.process.exec('echo hello')
 * await sandbox.kill()
 * ```
 *
 * @example Platform management
 * ```ts
 * const lizard = new Lizard({ apiKey: process.env.LIZARD_API_KEY })
 *
 * // Deploy from git
 * const deploy = await lizard.services.deploy({ projectId, name: 'api', repoUrl: '...', branch: 'main' })
 * const result = await deploy.wait()
 * console.log('Deployed to', result.url)
 *
 * // Add a Postgres addon and wire it to the service
 * const pg = await lizard.addons.create({ projectId, type: 'postgres' })
 * await lizard.secrets.set(projectId, {
 *   serviceId: result.serviceId,
 *   key: 'DATABASE_URL',
 *   value: `${{${pg.name}.DATABASE_URL}}`,
 * })
 * ```
 */
export class Lizard {
  private readonly config: ConnectionConfig
  private readonly projectRef: string | undefined
  private _platform: PlatformClient | undefined

  // ── Platform namespace APIs ───────────────────────────────────────────────
  /** Create, list and delete workspaces — the top of the ownership tree. */
  readonly workspaces: WorkspacesAPI
  /** Mint and revoke API keys, including keys scoped to one workspace or project. */
  readonly apiKeys: ApiKeysAPI
  /** List the regions workloads can be placed in. */
  readonly regions: RegionsAPI
  /** Account balance, burn rate and transactions. */
  readonly billing: BillingAPI
  /** Manage projects. */
  readonly projects: ProjectsAPI
  /** Deploy and manage services. */
  readonly services: ServicesAPI
  /** Manage addons (postgres, redis, s3, mysql, mongodb). */
  readonly addons: AddonsAPI
  /** Manage secrets and environment variables. */
  readonly secrets: SecretsAPI
  /** Manage custom domains. */
  readonly domains: DomainsAPI
  /** Query CPU, memory, network, disk, and cost metrics. */
  readonly metrics: MetricsAPI
  readonly storage: StorageAPI
  readonly github: GitHubAPI
  /** GitHub Actions on Lizard runners: `capacity()` before dispatching a job. Needs a key with no scopes. */
  readonly githubActions: GitHubActionsAPI
  /**
   * Lizard Git (lizard.build/git): repositories, issues, pull requests, reviews, CI runs,
   * releases, webhooks, branch rules. Needs a key with no scopes.
   */
  readonly git: GitAPI
  /**
   * Lizard Browsers: Chrome in the cloud, driven over the Chrome DevTools Protocol
   * (Playwright, Puppeteer), with residential proxies, saved profiles and CAPTCHA solving.
   * New browsers and profiles go to the client's `project` when one is set.
   */
  readonly browsers: BrowsersAPI

  constructor(opts: LizardOpts) {
    this.config = new ConnectionConfig(opts)
    this.projectRef = opts.project
    const platform = new PlatformClient(opts)
    this._platform = platform
    this.workspaces = new WorkspacesAPI(platform)
    this.apiKeys = new ApiKeysAPI(platform)
    this.regions = new RegionsAPI(platform)
    this.billing = new BillingAPI(platform)
    this.projects = new ProjectsAPI(platform)
    this.services = new ServicesAPI(platform)
    this.addons = new AddonsAPI(platform)
    this.secrets = new SecretsAPI(platform)
    this.domains = new DomainsAPI(platform)
    this.metrics = new MetricsAPI(platform)
    this.storage = new StorageAPI(platform)
    this.github = new GitHubAPI(platform)
    this.githubActions = new GitHubActionsAPI(platform)
    this.git = new GitAPI(this.config, opts.gitUrl)
    this.browsers = new BrowsersAPI(platform, async () => (this.projectRef ? this.projectId() : undefined))
  }

  // ── Sandbox convenience methods (backward-compatible) ──────────────────

  /** Resolve the client's project reference to a stable project ID (cached). */
  async projectId(): Promise<string> {
    if (!this.projectRef) throw new LizardError('No project set. Pass project in Lizard({ project }) to use sandbox APIs.')
    return resolveProjectId(this.projectRef, this.config)
  }

  private async connectionOpts(extra?: ConnectionOpts): Promise<ConnectionOpts> {
    return { apiKey: this.config.apiKey, apiUrl: this.config.apiUrl, ...extra }
  }

  /**
   * Create a new sandbox in this client's project.
   * @requires `project` to be set in the constructor.
   */
  async create(template?: string, opts?: Omit<SandboxOpts, 'project' | 'projectId'>): Promise<Sandbox> {
    const projectId = await this.projectId()
    const sandboxOpts: SandboxOpts = { ...opts, ...(await this.connectionOpts()), projectId }
    return template ? Sandbox.create(template, sandboxOpts) : Sandbox.create(sandboxOpts)
  }

  /** Connect to an existing sandbox by ID. Throws `NotFoundError` if it is gone. */
  async connect(sandboxId: string, opts?: ConnectionOpts): Promise<Sandbox> {
    return Sandbox.connect(sandboxId, await this.connectionOpts(opts))
  }

  /** List running sandboxes for the authenticated account. */
  async list(opts?: ConnectionOpts): Promise<SandboxInfo[]> {
    return Sandbox.list(await this.connectionOpts(opts))
  }

  // ── Volumes, bound to this client's project ───────────────────────────────

  /**
   * Persistent volumes in this client's project.
   *
   * The same calls as the static {@link Volume} methods, minus the `projectId`
   * argument — the client already knows it.
   *
   * @requires `project` to be set in the constructor.
   *
   * @example
   * ```ts
   * const lizard = new Lizard({ project: 'my-project' })
   * const vol = await lizard.volumes.getOrCreate('scratch', { sizeGb: 10 })
   * const sb  = await lizard.create('codex', { volumeName: 'scratch' })
   * ```
   */
  readonly volumes = {
    create: async (name: string, opts?: CreateVolumeOpts): Promise<Volume> =>
      Volume.create(await this.projectId(), name, { ...(await this.connectionOpts()), ...opts }),
    getOrCreate: async (name: string, opts?: CreateVolumeOpts): Promise<Volume> =>
      Volume.getOrCreate(await this.projectId(), name, { ...(await this.connectionOpts()), ...opts }),
    get: async (nameOrId: string, opts?: ConnectionOpts): Promise<Volume> =>
      Volume.get(await this.projectId(), nameOrId, { ...(await this.connectionOpts()), ...opts }),
    list: async (opts?: ConnectionOpts): Promise<VolumeInfo[]> =>
      Volume.list(await this.projectId(), { ...(await this.connectionOpts()), ...opts }),
    resize: async (nameOrId: string, sizeGb: number, opts?: ConnectionOpts): Promise<VolumeInfo> =>
      Volume.resize(await this.projectId(), nameOrId, sizeGb, { ...(await this.connectionOpts()), ...opts }),
    delete: async (nameOrId: string, opts?: ConnectionOpts): Promise<void> =>
      Volume.delete(await this.projectId(), nameOrId, { ...(await this.connectionOpts()), ...opts }),
  }

  /**
   * Shared volumes in this client's project: one disk several running sandboxes mount at the
   * same time. The same calls as the static {@link SharedVolume} methods.
   *
   * @example
   * ```ts
   * const vol = await lizard.sharedVolumes.create('team', { sizeGb: 20 })
   * await lizard.sharedVolumes.attach(vol.id, sandbox.sandboxId, { path: '/mnt/team' })
   * ```
   */
  readonly sharedVolumes = {
    create: async (name: string, opts: CreateSharedVolumeOpts): Promise<SharedVolumeInfo> =>
      SharedVolume.create(await this.projectId(), name, { ...(await this.connectionOpts()), ...opts }),
    list: async (opts?: ConnectionOpts): Promise<SharedVolumeInfo[]> =>
      SharedVolume.list(await this.projectId(), { ...(await this.connectionOpts()), ...opts }),
    get: async (volumeId: string, opts?: ConnectionOpts): Promise<SharedVolumeInfo> =>
      SharedVolume.get(volumeId, { ...(await this.connectionOpts()), ...opts }),
    attach: async (volumeId: string, sandboxId: string, opts: AttachSharedVolumeOpts): Promise<SharedVolumeAttachment> =>
      SharedVolume.attach(volumeId, sandboxId, { ...(await this.connectionOpts()), ...opts }),
    detach: async (volumeId: string, sandboxId: string, opts?: ConnectionOpts): Promise<void> =>
      SharedVolume.detach(volumeId, sandboxId, { ...(await this.connectionOpts()), ...opts }),
    delete: async (volumeId: string, opts?: ConnectionOpts): Promise<void> =>
      SharedVolume.delete(volumeId, { ...(await this.connectionOpts()), ...opts }),
  }

  // ── Account ───────────────────────────────────────────────────────────────

  /**
   * The account this credential belongs to — the SDK's `lizard whoami`.
   *
   * A **scoped** key never learns whose account it is: it gets only `scoped: true` and
   * its `scopes`, each project or workspace with its name. No id, username, avatar,
   * email, balance or plan -- a scoped key is meant to be handed to someone who is not
   * the account's member, or injected into a sandbox. An unscoped key or a session
   * sees the full account.
   *
   * Reading back `scopes` is the cheapest way to answer "what can this key reach".
   */
  async whoami(): Promise<Account> {
    return this.platform.get<Account>('/api/auth/me')
  }

  /** The underlying HTTP client, for endpoints this SDK does not wrap yet. */
  get platform(): PlatformClient {
    return this._platform!
  }
}

/**
 * The account behind a credential -- see {@link Lizard.whoami}.
 *
 * A scoped key gets only `scoped: true` and `scopes`; every other field is present only
 * for an unscoped key or a session.
 */
export interface Account {
  /** Absent for a scoped key. */
  id?: string
  /** Absent for a scoped key. */
  username?: string
  avatarUrl?: string | null
  /** True when the calling key is scoped, meaning the account fields are absent. */
  scoped?: boolean
  /** What the calling key may reach, by name. Present when `scoped` is true. */
  scopes?: Array<{
    type: 'workspace' | 'project'
    id: string
    name?: string | null
    /** For a project scope: the workspace it belongs to. */
    workspaceId?: string | null
    workspaceName?: string | null
  }>
  email?: string | null
  plan?: string
  billingStatus?: string
  balanceCents?: number
}
