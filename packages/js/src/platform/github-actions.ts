import type { PlatformClient } from './client'

/** Why `available` is 0 for a runner size. */
export type RunnerLimit = 'not-enabled' | 'trial' | 'account-jobs' | 'account-vcpu' | 'pool'

export interface RunnerSizeCapacity {
  /** small | medium | large | big */
  size: string
  /** The `runs-on` label, e.g. `lizard-small-ubuntu-2404`. */
  label: string
  vcpus: number
  /** Your jobs of this size running now. */
  active: number
  /** Your jobs of this size waiting for a runner. */
  queued: number
  oldestQueueWaitSeconds: number | null
  /** How many more jobs of this size would start at once if dispatched now (an estimate, not a reservation). */
  available: number
  /** On the trial: jobs of this size the trial has left. */
  trialJobsLeft?: number
  /** When `available` is 0: what holds a new job back. */
  limitedBy: RunnerLimit | null
}

export interface RunnerCapacity {
  /** False when GitHub Actions runners are not on for this account. */
  enabled: boolean
  /** When this was measured (ISO). */
  at: string
  account: {
    vcpuActive: number; vcpuLimit: number; jobsActive: number; jobsLimit: number
    vcpuQueued: number; jobsQueued: number; oldestQueueWaitSeconds: number | null; trial: boolean
  }
  sizes: RunnerSizeCapacity[]
  /** The shared runner pool, all accounts. */
  pool: {
    vcpus: number; vcpuUsed: number; vcpuFree: number; updatedAt: string | null
    regions: { region: string; vcpus: number; vcpuUsed: number; stale: boolean }[]
  }
}

/**
 * GitHub Actions jobs on Lizard runners (`runs-on: lizard-<size>-ubuntu-2404`).
 * Needs a key with no scopes.
 */
export class GitHubActionsAPI {
  constructor(private readonly client: PlatformClient) {}

  /**
   * What one more job of each runner size would get if dispatched now: for a CI router that
   * picks a job's `runs-on` label (your own runners, Lizard, another provider) before GitHub
   * dispatches it.
   *
   * @example
   * ```ts
   * const cap = await lizard.githubActions.capacity()
   * const medium = cap.sizes.find(s => s.size === 'medium')!
   * const label = medium.available > 0 ? medium.label : 'other-provider-label'
   * ```
   */
  capacity(): Promise<RunnerCapacity> {
    return this.client.get('/api/gha/capacity')
  }
}
