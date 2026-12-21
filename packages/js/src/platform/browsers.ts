import { type PlatformClient, query, segment } from './client'

/** small | medium | large. Medium is the default. */
export type BrowserSize = 'small' | 'medium' | 'large'

export interface BrowserViewport { width: number; height: number }

/** A browser as the API reports it. {@link Browser} adds `stop()`. */
export interface BrowserInfo {
  /** `brw_...` */
  id: string
  /** `starting`, `running`, `stopping`, `stopped` or `failed`. */
  status: string
  region: string
  size: BrowserSize
  /** Two-letter country of the residential proxy, or null. */
  country: string | null
  /** The proxy's display name (never its password), or null. */
  proxy: string | null
  profileId: string | null
  profileName: string | null
  solveCaptchas: boolean
  viewport: BrowserViewport | null
  /**
   * The Chrome DevTools Protocol WebSocket URL (`wss://...`). It carries an access token:
   * treat it like a password and do not log it. Playwright: `chromium.connectOverCDP(cdpUrl)`;
   * Puppeteer: `puppeteer.connect({ browserWSEndpoint: cdpUrl })`.
   */
  cdpUrl: string | null
  /** A page that shows the browser live. Carries an access token too: do not log it. */
  liveUrl: string | null
  createdAt: string
  stoppedAt: string | null
  /** When the browser stops by itself, or null for no limit. */
  expiresAt: string | null
  /** USD per hour while it runs, proxy traffic not included. */
  pricePerHour: number
  /** Why it failed, when `status` is `failed`. */
  error?: string | null
}

export interface CreateBrowserOpts {
  /** The project the browser belongs to. Defaults to the client's `project`, if set. */
  projectId?: string
  /** Two-letter country code: browse through a residential proxy in that country. */
  country?: string
  /** Your own proxy, e.g. `http://user:pass@host:port`. Stored encrypted; shown without its password. */
  proxy?: string
  /**
   * Keep cookies, logins and local storage between browsers: a profile id (`bprof_...`) or
   * name, or `'new'` for a new profile with a random name. One running browser per profile.
   */
  profile?: string
  /** `small`, `medium` (default) or `large`. */
  size?: BrowserSize
  /** Stop the browser after this many minutes (default 60; 0 = no limit). */
  timeoutMinutes?: number
  /** Solve CAPTCHAs automatically (default true). */
  solveCaptchas?: boolean
  viewport?: BrowserViewport
}

export interface BrowserCountry { code: string; name: string }

export interface BrowserCountries {
  countries: BrowserCountry[]
  /** USD per GB of residential proxy traffic. */
  proxyPricePerGb: number
  /** False when residential proxies are not available right now. */
  proxiesAvailable: boolean
}

export interface BrowserProfile {
  /** `bprof_...` */
  id: string
  name: string
  projectId: string
  region: string
  createdAt: string
  lastUsedAt: string | null
  /** The id of the running browser using this profile, or null. */
  inUseBy: string | null
}

export interface CreateBrowserProfileOpts {
  /** Left out: a random name such as `calm-otter`. */
  name?: string
  /** Defaults to the client's `project`, if set. */
  projectId?: string
}

/** What stopping a browser answers. */
export interface BrowserStopResult { id: string; status: 'stopped' }

/** A browser start answers only once Chrome is running (10-20 s), so it gets a longer timeout. */
const CREATE_TIMEOUT_MS = 150_000
const SECRET_FIELDS = ['cdpUrl', 'liveUrl'] as const
const INSPECT = Symbol.for('nodejs.util.inspect.custom')
function redacted(info: BrowserInfo): Record<string, unknown> {
  const shown: Record<string, unknown> = { ...(info as unknown as Record<string, unknown>) }
  for (const key of SECRET_FIELDS) if (shown[key]) shown[key] = '[redacted]'
  return shown
}

/**
 * A running (or stopped) browser. The fields are the API's {@link BrowserInfo};
 * `stop()` stops it and saves its profile.
 *
 * `cdpUrl` and `liveUrl` carry access tokens; `console.log(browser)` shows them redacted.
 */
export class Browser implements BrowserInfo {
  id!: string
  status!: string
  region!: string
  size!: BrowserSize
  country!: string | null
  proxy!: string | null
  profileId!: string | null
  profileName!: string | null
  solveCaptchas!: boolean
  viewport!: BrowserViewport | null
  cdpUrl!: string | null
  liveUrl!: string | null
  createdAt!: string
  stoppedAt!: string | null
  expiresAt!: string | null
  pricePerHour!: number
  error?: string | null
  declare private readonly api: BrowsersAPI

  constructor(info: BrowserInfo, api: BrowsersAPI) {
    Object.assign(this, info)
    // Not enumerable: the client (and its API key) stays out of JSON.stringify and console.log.
    Object.defineProperty(this, 'api', { value: api, enumerable: false })
    // Node's console.log / util.inspect show the token-carrying URLs redacted.
    Object.defineProperty(this, INSPECT, { enumerable: false, value: () => redacted(this) })
  }

  /** Stop this browser, saving its profile first (can take ~10 s). */
  async stop(): Promise<BrowserStopResult> {
    const result = await this.api.stop(this.id)
    this.status = result?.status ?? 'stopped'
    return result
  }
}

/** Browser profiles: cookies, logins and local storage kept between browsers. */
export class BrowserProfilesAPI {
  constructor(private readonly client: PlatformClient, private readonly defaultProjectId: () => Promise<string | undefined>) {}

  /** List profiles, optionally of one project. */
  list(opts?: { projectId?: string }): Promise<BrowserProfile[]> {
    return this.client.get<{ profiles: BrowserProfile[] }>(query('/api/browser-profiles', { projectId: opts?.projectId }))
      .then(r => r.profiles)
  }

  /** Create a profile. No name: a random one such as `calm-otter`. */
  async create(opts: CreateBrowserProfileOpts = {}): Promise<BrowserProfile> {
    const projectId = opts.projectId ?? await this.defaultProjectId()
    const body: Record<string, unknown> = {}
    if (opts.name !== undefined) body.name = opts.name
    if (projectId !== undefined) body.projectId = projectId
    return this.client.post('/api/browser-profiles', body)
  }

  /** A profile by id (`bprof_...`) or name. */
  get(ref: string): Promise<BrowserProfile> {
    return this.client.get(`/api/browser-profiles/${segment(ref)}`)
  }

  /** Rename a profile (by id or name). */
  rename(ref: string, name: string): Promise<BrowserProfile> {
    return this.client.patch(`/api/browser-profiles/${segment(ref)}`, { name })
  }

  /** Delete a profile (by id or name) and everything saved in it. */
  async delete(ref: string): Promise<void> {
    await this.client.delete(`/api/browser-profiles/${segment(ref)}`)
  }
}

/**
 * Lizard Browsers: Chrome in the cloud that your code drives over the Chrome DevTools
 * Protocol, with residential proxies, saved profiles and CAPTCHA solving.
 *
 * @example
 * ```ts
 * import { chromium } from 'playwright'
 *
 * const browser = await lizard.browsers.create({ country: 'us', profile: 'new' })
 * try {
 *   const chrome = await chromium.connectOverCDP(browser.cdpUrl!)
 *   const page = chrome.contexts()[0].pages()[0] ?? await chrome.contexts()[0].newPage()
 *   await page.goto('https://example.com')
 *   console.log(await page.title())
 * } finally {
 *   await browser.stop()
 * }
 * ```
 */
export class BrowsersAPI {
  /** Profiles: cookies, logins and local storage kept between browsers. */
  readonly profiles: BrowserProfilesAPI

  constructor(private readonly client: PlatformClient, private readonly defaultProjectId: () => Promise<string | undefined> = async () => undefined) {
    this.profiles = new BrowserProfilesAPI(client, defaultProjectId)
  }

  /**
   * Start a browser. Answers once Chrome is running (usually 10-20 s).
   *
   * Errors carry the server's `code`: `PROFILE_IN_USE` (409), `PROFILE_NOT_FOUND` (404),
   * `PROFILE_NAME_TAKEN` (409), `BROWSER_START_FAILED` (502), `PROXY_NOT_CONFIGURED` (503).
   */
  async create(opts: CreateBrowserOpts = {}): Promise<Browser> {
    const projectId = opts.projectId ?? await this.defaultProjectId()
    const body: Record<string, unknown> = {}
    if (projectId !== undefined) body.projectId = projectId
    for (const key of ['country', 'proxy', 'profile', 'size', 'timeoutMinutes', 'solveCaptchas', 'viewport'] as const) {
      if (opts[key] !== undefined) body[key] = opts[key]
    }
    const info = await this.client.post<BrowserInfo>('/api/browsers', body, CREATE_TIMEOUT_MS)
    return new Browser(info, this)
  }

  /** List browsers, optionally of one project. */
  async list(opts?: { projectId?: string }): Promise<Browser[]> {
    const r = await this.client.get<{ browsers: BrowserInfo[] }>(query('/api/browsers', { projectId: opts?.projectId }))
    return r.browsers.map(b => new Browser(b, this))
  }

  /** A browser by id. */
  async get(id: string): Promise<Browser> {
    return new Browser(await this.client.get<BrowserInfo>(`/api/browsers/${segment(id)}`), this)
  }

  /** Stop a browser, saving its profile first (can take ~10 s). */
  stop(id: string): Promise<BrowserStopResult> {
    return this.client.delete<BrowserStopResult>(`/api/browsers/${segment(id)}`)
  }

  /** Countries residential proxies can browse from, and the proxy price. */
  countries(): Promise<BrowserCountries> {
    return this.client.get('/api/browsers/countries')
  }
}
