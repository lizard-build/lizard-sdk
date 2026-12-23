import { ConnectionConfig, ConnectionOpts } from '../config'
import { handleApiError } from '../errors'

/** Where one sandbox mounts a shared volume. */
export interface SharedVolumeAttachment {
  id: string
  volumeId: string
  sandboxId: string
  /** Where it is mounted in the sandbox, e.g. `/mnt/team`. */
  path: string
  readOnly: boolean
  /** `false` while a resumed sandbox has not mounted it again yet. */
  mounted: boolean
  createdAt: string
  /** Why the last mount failed, when it did. */
  lastError?: string
}

export interface SharedVolumeInfo {
  id: string
  name: string
  projectId: string
  region: string
  sizeGb: number
  createdAt: string
  attachments: SharedVolumeAttachment[]
}

export interface CreateSharedVolumeOpts extends ConnectionOpts {
  /** Whole GB, 1 to 100. Fixed: a shared volume cannot be resized. All of it is billed until it is deleted, used or not. */
  sizeGb: number
  /** Default `'us-east-1'`, the only region with shared volumes. The sandboxes must be in the same one. */
  region?: string
}

export interface AttachSharedVolumeOpts extends ConnectionOpts {
  /** Where to mount it in the sandbox, e.g. `/mnt/team`. */
  path: string
  /** Enforced on the volume's side, whatever the sandbox does. */
  readOnly?: boolean
}

async function call<T>(opts: ConnectionOpts | undefined, method: string, path: string, body?: unknown): Promise<T> {
  const config = new ConnectionConfig(opts)
  const res = await fetch(`${config.apiUrl}${path}`, {
    redirect: 'error',
    method,
    headers: config.headers,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) await handleApiError(res)
  return res.json() as Promise<T>
}

const e = encodeURIComponent

/**
 * A shared volume: one disk that several running sandboxes of a project mount at the same
 * time, unlike a {@link Volume}, which one sandbox has at a time. It is attached to a sandbox
 * that already runs, at a path you choose.
 *
 * It is reached over the network: good for large files and for passing results between
 * sandboxes, slow for many small files (`node_modules`, git checkouts, builds). There is one
 * copy of the data and no backup, and a sandbox snapshot does not include it.
 */
export class SharedVolume {
  /** Create one. Throws `ConflictError` if the project has one with this name, or the account is at its limit. */
  static async create(projectId: string, name: string, opts: CreateSharedVolumeOpts): Promise<SharedVolumeInfo> {
    return call(opts, 'POST', '/api/shared-volumes', { projectId, name, sizeGb: opts.sizeGb, region: opts.region ?? 'us-east-1' })
  }

  /** The project's shared volumes and the sandboxes that mount them. */
  static async list(projectId: string, opts?: ConnectionOpts): Promise<SharedVolumeInfo[]> {
    return (await call<{ volumes: SharedVolumeInfo[] }>(opts, 'GET', `/api/shared-volumes?projectId=${e(projectId)}`)).volumes
  }

  static async get(volumeId: string, opts?: ConnectionOpts): Promise<SharedVolumeInfo> {
    return call(opts, 'GET', `/api/shared-volumes/${e(volumeId)}`)
  }

  /** Mount it in a running sandbox of the same project and region. A resumed sandbox gets it back by itself. */
  static async attach(volumeId: string, sandboxId: string, opts: AttachSharedVolumeOpts): Promise<SharedVolumeAttachment> {
    return call(opts, 'POST', `/api/sandboxes/${e(sandboxId)}/shared-volumes`, { volumeId, path: opts.path, ...(opts.readOnly ? { readOnly: true } : {}) })
  }

  /** Unmount it from a sandbox; pending writes are saved first and the files stay on the volume. */
  static async detach(volumeId: string, sandboxId: string, opts?: ConnectionOpts): Promise<void> {
    await call(opts, 'DELETE', `/api/sandboxes/${e(sandboxId)}/shared-volumes/${e(volumeId)}`)
  }

  /** Delete it and every file on it. Throws `ConflictError` while a sandbox mounts it. */
  static async delete(volumeId: string, opts?: ConnectionOpts): Promise<void> {
    await call(opts, 'DELETE', `/api/shared-volumes/${e(volumeId)}`)
  }
}
