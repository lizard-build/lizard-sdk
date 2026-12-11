import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

export const DEFAULT_API_URL = 'https://lizard.build'
export const DEFAULT_SANDBOX_TIMEOUT_MS = 5 * 60 * 1000 // 5 minutes
export const DEFAULT_SANDBOX_REGION = 'us-east-1'

export interface ConnectionOpts {
  apiKey?: string
  apiUrl?: string
  timeoutMs?: number
  requestTimeoutMs?: number
}

/**
 * The token `lizard login` saved (~/.lizard/config.json, or $LIZARD_HOME/.lizard), used
 * when no key is passed and LIZARD_API_KEY is unset. Coding agents often have the CLI
 * signed in already; before this, the SDK still asked them for a separate API key and
 * one stopped there (11 Dec 2026). The same order Modal's SDK uses with ~/.modal.toml.
 */
export function cliToken(): string | undefined {
  try {
    const dir = process.env.LIZARD_HOME ? join(process.env.LIZARD_HOME, '.lizard') : join(homedir(), '.lizard')
    const token = JSON.parse(readFileSync(join(dir, 'config.json'), 'utf8'))?.credentials?.accessToken
    return typeof token === 'string' && token ? token : undefined
  } catch {
    return undefined
  }
}


export class ConnectionConfig {
  readonly apiKey: string
  /** The key came from `lizard login`: a session token unless it is a `liz_` key. */
  readonly fromCli: boolean
  readonly apiUrl: string
  readonly timeoutMs: number
  readonly requestTimeoutMs: number

  constructor(opts?: ConnectionOpts) {
    const given = opts?.apiKey ?? process.env.LIZARD_API_KEY
    const cli = given ? undefined : cliToken()
    this.apiKey = given ?? cli ?? ''
    this.fromCli = Boolean(cli)
    this.apiUrl = opts?.apiUrl ?? process.env.LIZARD_API_URL ?? DEFAULT_API_URL
    this.timeoutMs = opts?.timeoutMs ?? DEFAULT_SANDBOX_TIMEOUT_MS
    this.requestTimeoutMs = opts?.requestTimeoutMs ?? 120_000

    if (!this.apiKey) {
      throw new Error(
        'Lizard API key is required. Set LIZARD_API_KEY, pass apiKey in options, or sign in with `lizard login`.'
      )
    }
  }

  /**
   * An API key goes in X-API-Key. A CLI sign-in is a session token, which the platform
   * reads only from `Authorization: Bearer`.
   */
  get authHeaders(): Record<string, string> {
    return this.fromCli && !this.apiKey.startsWith('liz_') ? { Authorization: `Bearer ${this.apiKey}` } : { 'X-API-Key': this.apiKey }
  }

  get headers(): Record<string, string> {
    return {
      ...this.authHeaders,
      'Content-Type': 'application/json',
    }
  }
}
