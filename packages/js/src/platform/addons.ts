import type { PlatformClient, StreamEvent } from './client'
import type { PauseState, SleepOpts, SleepSetting } from './projects'

export type AddonType = 'postgres' | 'mysql' | 'mongodb' | 'mongo' | 'redis' | 's3'

export interface Addon {
  id: string
  name: string
  type: AddonType
  /** The project the addon belongs to. Filled in by the SDK: the API does not return it. */
  projectId: string
  status: 'none' | 'running' | 'crashed' | 'stopped' | 'paused' | 'provisioning' | 'failed'
  /** @deprecated The API does not return it: always undefined. Use {@link status}. */
  deployStatus?: string
  /** Engine version, from `config.version`. */
  version?: string
  /**
   * @deprecated The API does not return it: always undefined. Connection details are in
   * {@link connection}, and the variables in {@link AddonsAPI.secrets}.
   */
  env?: Record<string, string>
  /** The name the addon's variables are referenced by, e.g. `${{postgres.DATABASE_URL}}`. */
  instanceName?: string
  hostname?: string
  /** Stored settings: `version`, `vcpu`, `memoryMb`, `storageSize`, ... */
  config?: { version?: string; vcpu?: number; memoryMb?: number; storageSize?: string; [key: string]: unknown }
  /** How to connect (host, port, user, ...), once provisioned. */
  connection?: Record<string, unknown> | null
  volume?: { id: string; name: string; sizeMb: number; status: string; usedBytes?: number | null } | null
  region?: string | null
  statusDetail?: string | null
  createdAt?: number
}

/** Fills in what the API leaves out: the project id, and the version from `config`. */
function withProject(projectId: string, addon: Addon): Addon {
  return { ...addon, projectId: addon.projectId ?? projectId, version: addon.version ?? addon.config?.version }
}

export interface CreateAddonOpts {
  projectId: string
  type: AddonType
  name?: string
  version?: string
  region?: string
  /** vCPU count */
  vcpu?: number
  /** Memory in MB */
  memoryMb?: number
  /** Storage in GB */
  storageGb?: number
}

export class AddonsAPI {
  constructor(private readonly client: PlatformClient) {}

  /** List all addons in a project. */
  list(opts: { projectId: string }): Promise<Addon[]> {
    return this.client.get<Addon[]>(`/api/projects/${encodeURIComponent(opts.projectId)}/addons`)
      .then(items => items.map(a => withProject(opts.projectId, a)))
  }

  /** Get an addon by ID. */
  get(projectId: string, addonId: string): Promise<Addon> {
    return this.list({ projectId }).then(items => {
      const addon = items.find(a => a.id === addonId)
      if (!addon) throw new Error('Addon not found')
      return addon
    })
  }

  /**
   * Create a new managed addon (database, cache, or object store).
   *
   * @example
   * ```ts
   * const pg = await lizard.addons.create({ projectId, type: 'postgres' })
   * // Inject into a service:
   * await lizard.secrets.set({ serviceId: svcId, key: 'DATABASE_URL', value: `${{${pg.name}.DATABASE_URL}}` })
   * ```
   */
  async create(opts: CreateAddonOpts): Promise<Addon> {
    const addon = await this.client.post<Addon>(`/api/projects/${encodeURIComponent(opts.projectId)}/addons`, {
      type: opts.type === 'mongodb' ? 'mongo' : opts.type, name: opts.name, region: opts.region,
      config: { version: opts.version,
        cpuLimit: opts.vcpu === undefined ? undefined : `${opts.vcpu * 1000}m`,
        memoryLimit: opts.memoryMb === undefined ? undefined : `${opts.memoryMb}Mi`,
        storageSize: opts.storageGb === undefined ? undefined : `${opts.storageGb}Gi` },
    })
    // The create route provisions with the type's default CPU and memory whatever
    // config says, so they are applied afterwards, as resize() does.
    if (opts.vcpu !== undefined || opts.memoryMb !== undefined) {
      await this.client.applyConfig(opts.projectId, {
        addons: [{ id: addon.id, limits: { vcpu: opts.vcpu, memoryMb: opts.memoryMb } }],
      })
      return this.get(opts.projectId, addon.id)
    }
    return withProject(opts.projectId, addon)
  }

  /** Delete an addon. */
  delete(projectId: string, addonId: string): Promise<void> {
    return this.client.delete(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}`)
  }

  /** Resize an addon (CPU / memory / storage). */
  async resize(projectId: string, addonId: string, opts: { vcpu?: number; memoryMb?: number; storageGb?: number }): Promise<Addon> {
    await this.client.applyConfig(projectId, {
      addons: [{ id: addonId, limits: { vcpu: opts.vcpu, memoryMb: opts.memoryMb },
        storageSize: opts.storageGb === undefined ? undefined : `${opts.storageGb}Gi` }],
    })
    return this.get(projectId, addonId)
  }

  /** Restart an addon. */
  redeploy(projectId: string, addonId: string): Promise<void> {
    return this.client.post(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/redeploy`, {})
  }

  /**
   * Pause a managed database: it scales to 0 (connections are refused) and keeps its host,
   * port, password and data. Postgres and Redis.
   */
  pause(projectId: string, addonId: string): Promise<PauseState> {
    return this.client.post(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/pause`, {})
  }

  /** Resume a paused database: same host, port, password and data. */
  resume(projectId: string, addonId: string): Promise<PauseState> {
    return this.client.post(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/resume`, {})
  }

  /** Serverless setting of a database (Postgres, Redis). */
  getSleep(projectId: string, addonId: string): Promise<SleepSetting> {
    return this.client.get(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/sleep`)
  }

  /** Make a database serverless (sleep when idle, wake on the next connection) or always on. */
  setSleep(projectId: string, addonId: string, opts: SleepOpts): Promise<SleepSetting> {
    return this.client.put(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/sleep`, opts)
  }
  rename(projectId: string, addonId: string, name: string): Promise<unknown> {
    return this.client.patch(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}`, { name })
  }
  secrets(projectId: string, addonId: string): Promise<Array<{ key: string; value: string }>> {
    return this.client.get(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/secrets`)
  }
  /**
   * Stream an addon's logs as server-sent events. The stream does not end on its own:
   * stop iterating, or abort `signal`, to close it.
   *
   * @example
   * ```ts
   * for await (const ev of lizard.addons.logs(projectId, addonId)) console.log(ev.data)
   * ```
   */
  logs(projectId: string, addonId: string, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    return this.client.events(`/api/projects/${encodeURIComponent(projectId)}/addons/${encodeURIComponent(addonId)}/logs`, { signal })
  }

}
