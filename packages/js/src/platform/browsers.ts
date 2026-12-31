import { NotFoundError } from '../errors'
import { type PlatformClient, query, segment } from './client'

/** Medium is the default. Big (16 vCPU, 32 GB) needs a paid plan. */
export type BrowserSize = 'small' | 'medium' | 'large' | 'big'

export interface BrowserViewport { width: number; height: number }

/** A browser as the API reports it. {@link Browser} adds `stop()`. */
export interface BrowserInfo {
  /** `brw_...` */
  id: string
  /** `starting`, `running`, `paused` (its sandbox was paused), `stopped` or `failed` (see `error`). */
  status: string
  region: string
  size: BrowserSize
  /** Two-letter country of the residential proxy, or null. */
  country: string | null
  /** The city its residential proxy is in, or null. Missing from older servers. */
  city?: string | null
  /** The proxy's display name (never its password), or null. */
  proxy: string | null
  profileId: string | null
  profileName: string | null
  solveCaptchas: boolean
  viewport: BrowserViewport | null
  /** Pages always render at the viewport size. Missing from older servers. */
  fixedViewport?: boolean
  /** Code may resize the browser window over CDP. Missing from older servers. */
  allowResizing?: boolean
  /**
   * The Chrome DevTools Protocol WebSocket URL (`wss://...`). It carries an access token:
   * treat it like a password and do not log it. Playwright: `chromium.connectOverCDP(cdpUrl)`;
   * Puppeteer: `puppeteer.connect({ browserWSEndpoint: cdpUrl })`.
   */
  cdpUrl: string | null
  /** A page that shows the browser live. Carries an access token too: do not log it. */
  liveUrl: string | null
  /** The whole desktop the browser runs on (VNC), while it runs. Carries an access token: do not log it. */
  desktopUrl: string | null
  createdAt: string
  stoppedAt: string | null
  /** When the browser stops by itself, or null for no limit. */
  expiresAt: string | null
  /** USD per hour while it runs, proxy traffic not included. */
  pricePerHour: number
  /** Labels given at create (`metadata`). */
  metadata: Record<string, string>
  /** Seconds from start to stop (or now). */
  durationSeconds: number
  /** USD so far at `pricePerHour` (proxy traffic not included). */
  browserCost: number
  /** Bytes sent and received through the residential proxy, read once a minute and at the stop. Missing from older servers. */
  proxyBytes?: number
  /** USD so far for `proxyBytes`. */
  proxyCost?: number
  /** Why it failed, when `status` is `failed`. */
  error?: string | null
}

export interface CreateBrowserOpts {
  /** The project the browser belongs to. Defaults to the client's `project`, if set. */
  projectId?: string
  /**
   * Two-letter country code: browse through a residential proxy in that country. `null` = no
   * proxy, also when the profile has a country. Left out, the profile's country is used, if it has one.
   */
  country?: string | null
  /** Not available yet: the server answers `CITIES_NOT_AVAILABLE`. Pass only `country`. */
  city?: string
  /** Your own proxy, e.g. `http://user:pass@host:port`. Stored encrypted; shown without its password. */
  proxy?: string
  /**
   * Keep cookies, logins and local storage between browsers: a profile id (`bprof_...`) or
   * name, or `'new'` for a new profile with a random name. One running browser per profile.
   */
  profile?: string
  /** `small`, `medium` (default), `large` or `big`. */
  size?: BrowserSize
  /** Stop the browser after this many minutes (default 60, at most 10080; 0 = no limit). */
  timeoutMinutes?: number
  /** Solve reCAPTCHA v2 and Cloudflare Turnstile automatically (default true). */
  solveCaptchas?: boolean
  /** 640-3840 by 480-2160 pixels (default 1920 by 1080). */
  viewport?: BrowserViewport
  /** Pages always render at the viewport size, whatever size your code asks for (default true). */
  fixedViewport?: boolean
  /** Your code may resize the browser window over CDP (default false). Sites can notice a resized window. */
  allowResizing?: boolean
  /**
   * Start with one of the project's environments, by name or id: its variables, agent
   * instructions and GitHub repositories. `'default'`, or left out, is the project's own; `'none'` is nothing.
   * Anyone with the browser's `cdpUrl`, `liveUrl` or `desktopUrl` can read them.
   */
  environment?: string
  /** The coding agents signed in with the project's logins, such as `['claude', 'codex']`. Left out, every connected one; `[]`, none. */
  agents?: string[]
  /** Labels to find it by later (`list({ metadata })`): up to 10 keys (key <= 64, value <= 256 characters). */
  metadata?: Record<string, string>
  /**
   * Retry-safe launch: the same key (1-128 characters) within 24 h answers the browser the
   * first request made, never a second one, also when that browser has stopped since (check
   * `status`). Sent as the `Idempotency-Key` header.
   */
  idempotencyKey?: string
}

/**
 * Label filters for `list()`: `{ job: 'crawl-42' }` (that value) or `{ job: true }` (has the key);
 * or the API's own `['job', 'team=growth']`. All must match.
 */
export type BrowserMetadataFilter = Record<string, string | true> | string[]

export interface ListBrowsersOpts {
  projectId?: string
  /** `running` (starting or running), `stopped`, or `all` (default). */
  status?: 'running' | 'stopped' | 'all'
  metadata?: BrowserMetadataFilter
  /** Page size, 1-100 (default 50). */
  limit?: number
  /** The `nextCursor` of the previous page. */
  cursor?: string
}

export interface BrowserPage { browsers: Browser[]; nextCursor: string | null }

export interface ListBrowserProfilesOpts {
  projectId?: string
  /** Only profiles whose name contains this (case-insensitive). */
  query?: string
  /** Page size, 1-100 (default 50). */
  limit?: number
  /** The `nextCursor` of the previous page. */
  cursor?: string
}

export interface BrowserProfilePage { profiles: BrowserProfile[]; nextCursor: string | null }

/** How the browser goes out to the internet. */
export interface BrowserProxyInfo {
  /** `lizard` (a residential proxy in `country`), `custom` (your proxy) or `direct`. */
  mode: 'lizard' | 'custom' | 'direct'
  country: string | null
  /** Missing from older servers. */
  city?: string | null
  /** The proxy's display name (never its password), or null. */
  proxy: string | null
  /** The IP address the internet sees, checked while it runs; null when it could not be checked. */
  exitIp: string | null
}

/**
 * A proxy change, exactly one of: `{ rotate: true }` (a new residential IP in the same place),
 * `{ country: 'de' }` or `{ country: 'de', city: 'Berlin' }`, `{ mode: 'direct' }` (no proxy), `{ proxy: 'http://user:pass@host:port' }`.
 */
export type BrowserProxyChange = { rotate: true } | { country: string; city?: string } | { mode: 'direct' } | { proxy: string }

export interface BrowserDownload {
  name: string
  /** Bytes. */
  size: number
  modifiedAt: string
}

export interface BrowserUpload {
  /**
   * Where the file is inside the browser's machine. Puppeteer's `uploadFile(path)` and CDP's
   * `DOM.setFileInputFiles` take it; Playwright's `setInputFiles` reads files of your own machine instead.
   */
  path: string
  /** The name it got there (made safe: letters, digits, `._-+()@` and spaces). */
  name: string
  size: number
}

export interface BrowserLimits {
  /** Browsers running (or starting) that you can reach. */
  running: number
  /** The account's running-sandbox limit, which browsers count toward; null when the limit is in vCPU. */
  runningLimit: number | null
  /** `sandboxes` or `vcpu`: what the account's limit counts. */
  unit: string | null
  /** The account's vCPU limit for running sandboxes, when `unit` is `vcpu`. */
  vcpuLimit: number | null
}

/** Uploads are at most 25 MB. */
export const BROWSER_UPLOAD_MAX_BYTES = 25 * 1024 * 1024

export interface BrowserCountry { code: string; name: string }

export interface BrowserCountries {
  countries: BrowserCountry[]
  /** USD per GB of residential proxy traffic. */
  proxyPricePerGb: number
  /** False when residential proxies are not available right now. */
  proxiesAvailable: boolean
  /** Whether `city` can be used right now. Missing from older servers. */
  citiesAvailable?: boolean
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
  /** Where its browsers go out from when `create()` names no place, or null. Missing from older servers. */
  country?: string | null
  city?: string | null
  /** Where the newest browser that used it went out from; null for one no browser has used. Missing from older servers. */
  lastLocation?: BrowserProfileLocation | null
}

/** Where a profile's last browser went out from: a residential proxy (`country`), your own proxy (`custom`) or `direct`. */
export interface BrowserProfileLocation {
  mode: 'country' | 'custom' | 'direct'
  country: string | null
  city: string | null
}

/** What to change of a profile; anything left out stays as it is. */
export interface UpdateBrowserProfileOpts {
  name?: string
  /** Where its browsers go out from when `create()` names no place; `null` = nowhere in particular. A new country without a `city` clears the city. */
  country?: string | null
  /** A city of `country`: pass both. */
  city?: string | null
}

/** Which project a profile *name* is looked up in. Ids (`bprof_...`) need none. */
export interface BrowserProfileRefOpts {
  /** Defaults to the client's `project`, if set, else the account's default project. */
  projectId?: string
}

export interface CreateBrowserProfileOpts {
  /** Left out: a random name such as `calm-otter`. */
  name?: string
  /** Defaults to the client's `project`, if set. */
  projectId?: string
  /** Where its browsers go out from when `create()` names no place. */
  country?: string
  /** A city of `country`. */
  city?: string
}

/** What stopping a browser answers. */
export interface BrowserStopResult { id: string; status: 'stopped' }

/** A browser start answers only once Chrome is running (2-15 s), so it gets a longer timeout. */
const CREATE_TIMEOUT_MS = 150_000
const SECRET_FIELDS = ['cdpUrl', 'liveUrl', 'desktopUrl'] as const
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
 * `cdpUrl`, `liveUrl` and `desktopUrl` carry access tokens; `console.log(browser)` shows them redacted.
 */
export class Browser implements BrowserInfo {
  id!: string
  status!: string
  region!: string
  size!: BrowserSize
  country!: string | null
  city?: string | null
  proxy!: string | null
  profileId!: string | null
  profileName!: string | null
  solveCaptchas!: boolean
  viewport!: BrowserViewport | null
  fixedViewport?: boolean
  allowResizing?: boolean
  cdpUrl!: string | null
  liveUrl!: string | null
  desktopUrl!: string | null
  createdAt!: string
  stoppedAt!: string | null
  expiresAt!: string | null
  pricePerHour!: number
  metadata!: Record<string, string>
  durationSeconds!: number
  browserCost!: number
  proxyBytes?: number
  proxyCost?: number
  error?: string | null
  declare private readonly api: BrowsersAPI

  constructor(info: BrowserInfo, api: BrowsersAPI) {
    // Older servers leave these out.
    this.desktopUrl = null
    this.metadata = {}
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

  /** How it goes out now: mode, proxy, country and the exit IP (checked live, can take a few seconds). */
  getProxy(): Promise<BrowserProxyInfo> {
    return this.api.getProxy(this.id)
  }

  /** Change the proxy while it runs (exactly one of rotate, country, mode: 'direct', proxy). Updates this object. */
  async setProxy(change: BrowserProxyChange): Promise<this> {
    const fresh = await this.api.setProxy(this.id, change)
    Object.assign(this, browserFields(fresh))
    return this
  }

  /** A new residential IP in the same country, and city if it has one. Updates this object. */
  rotateProxy(): Promise<this> {
    return this.setProxy({ rotate: true })
  }

  /** Files it downloaded (finished ones), newest first. */
  downloads(): Promise<BrowserDownload[]> {
    return this.api.downloads(this.id)
  }

  /** A downloaded file's bytes, by its name in `downloads()`. */
  download(name: string): Promise<Uint8Array> {
    return this.api.download(this.id, name)
  }

  /** Put a file (up to 25 MB) into the browser's ~/Uploads; answers its `path` there, for a file input. */
  upload(name: string, data: Uint8Array | ArrayBuffer | string): Promise<BrowserUpload> {
    return this.api.upload(this.id, name, data)
  }
}

/** A Browser's API fields, without its client. */
function browserFields(b: Browser): BrowserInfo {
  return { ...(b as unknown as BrowserInfo) }
}

function toBase64(data: Uint8Array | ArrayBuffer | string): { b64: string; size: number } {
  const bytes = typeof data === 'string' ? new TextEncoder().encode(data) : data instanceof Uint8Array ? data : new Uint8Array(data)
  if (typeof Buffer !== 'undefined') return { b64: Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength).toString('base64'), size: bytes.byteLength }
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return { b64: btoa(s), size: bytes.byteLength }
}

/** The `metadata` query values: `key` (has it) or `key=value`. */
export function metadataFilterValues(filter: BrowserMetadataFilter | undefined): string[] {
  if (!filter) return []
  if (Array.isArray(filter)) return filter
  return Object.entries(filter).map(([k, v]) => (v === true ? k : `${k}=${v}`))
}

/** GET /api/browsers with its filters; `metadata` repeats. */
export function browserListPath(opts: ListBrowsersOpts = {}): string {
  const qs = new URLSearchParams()
  if (opts.projectId !== undefined) qs.set('projectId', opts.projectId)
  if (opts.status !== undefined) qs.set('status', opts.status)
  for (const m of metadataFilterValues(opts.metadata)) qs.append('metadata', m)
  if (opts.limit !== undefined) qs.set('limit', String(opts.limit))
  if (opts.cursor) qs.set('cursor', opts.cursor)
  return qs.size ? `/api/browsers?${qs}` : '/api/browsers'
}

/** One page, from `{items, nextCursor}`, an older `{items}` or a bare array. */
function page<T>(res: unknown, key: 'browsers' | 'profiles'): { items: T[]; nextCursor: string | null } {
  if (Array.isArray(res)) return { items: res as T[], nextCursor: null }
  const r = (res ?? {}) as Record<string, unknown>
  return { items: Array.isArray(r[key]) ? r[key] as T[] : [], nextCursor: typeof r.nextCursor === 'string' && r.nextCursor ? r.nextCursor : null }
}

/** Every item of every page; stops if a cursor repeats. */
async function* followPages<T>(first: string | undefined, fetchPage: (cursor: string | undefined) => Promise<{ items: T[]; nextCursor: string | null }>): AsyncGenerator<T> {
  const seen = new Set<string>()
  let cursor = first
  for (;;) {
    const p = await fetchPage(cursor)
    yield* p.items
    if (!p.nextCursor || seen.has(p.nextCursor)) return
    seen.add(p.nextCursor)
    cursor = p.nextCursor
  }
}

/** Browser profiles: cookies, logins and local storage kept between browsers. */
export class BrowserProfilesAPI {
  constructor(private readonly client: PlatformClient, private readonly defaultProjectId: () => Promise<string | undefined>) {}

  /** One page of profiles, newest first (`query` matches the name). `iterate()` follows every page. */
  async list(opts: ListBrowserProfilesOpts = {}): Promise<BrowserProfile[]> {
    return (await this.listPage(opts)).profiles
  }

  /** One page of profiles and the cursor of the next (null on the last page). */
  async listPage(opts: ListBrowserProfilesOpts = {}): Promise<BrowserProfilePage> {
    const r = page<BrowserProfile>(await this.client.get(query('/api/browser-profiles', {
      projectId: opts.projectId, query: opts.query, limit: opts.limit, cursor: opts.cursor || undefined,
    })), 'profiles')
    return { profiles: r.items, nextCursor: r.nextCursor }
  }

  /** Every profile, page after page: `for await (const p of lizard.browsers.profiles.iterate({ query: 'shop' }))`. */
  iterate(opts: ListBrowserProfilesOpts = {}): AsyncGenerator<BrowserProfile> {
    return followPages(opts.cursor, async cursor => {
      const p = await this.listPage({ ...opts, cursor })
      return { items: p.profiles, nextCursor: p.nextCursor }
    })
  }

  /** Create a profile. No name: a random one such as `calm-otter`. */
  async create(opts: CreateBrowserProfileOpts = {}): Promise<BrowserProfile> {
    const projectId = opts.projectId ?? await this.defaultProjectId()
    const body: Record<string, unknown> = {}
    if (opts.name !== undefined) body.name = opts.name
    if (projectId !== undefined) body.projectId = projectId
    if (opts.country !== undefined) body.country = opts.country
    if (opts.city !== undefined) body.city = opts.city
    return this.client.post('/api/browser-profiles', body)
  }

  /** A profile by id (`bprof_...`) or name. */
  async get(ref: string, opts: BrowserProfileRefOpts = {}): Promise<BrowserProfile> {
    return this.client.get(await this.path(ref, opts))
  }

  /** Rename a profile (by id or name). */
  rename(ref: string, name: string, opts: BrowserProfileRefOpts = {}): Promise<BrowserProfile> {
    return this.update(ref, { name }, opts)
  }

  /** Change a profile's name, or where its browsers go out from (`country`, `city`; `country: null` = no place). */
  async update(ref: string, changes: UpdateBrowserProfileOpts, opts: BrowserProfileRefOpts = {}): Promise<BrowserProfile> {
    return this.client.patch(await this.path(ref, opts), changes)
  }

  /** Delete a profile (by id or name) and everything saved in it. */
  async delete(ref: string, opts: BrowserProfileRefOpts = {}): Promise<void> {
    await this.client.delete(await this.path(ref, opts))
  }

  /** Names are per project: a name is looked up in the project `create()` would put it in. */
  private async path(ref: string, opts: BrowserProfileRefOpts): Promise<string> {
    if (ref.startsWith('bprof_')) return `/api/browser-profiles/${segment(ref)}`
    const projectId = opts.projectId ?? await this.defaultProjectId()
    if (!/[\\/]/.test(ref)) return query(`/api/browser-profiles/${segment(ref)}`, { projectId })
    // The API's address cannot carry a slash inside a name: find its id.
    for await (const p of this.iterate({ projectId, query: ref })) {
      if (p.name.toLowerCase() === ref.toLowerCase()) return `/api/browser-profiles/${segment(p.id)}`
    }
    const err = new NotFoundError('Profile not found')
    err.status = 404
    err.code = 'PROFILE_NOT_FOUND'
    throw err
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
 *   await chrome.close() // disconnects, so the script can exit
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
   * Start a browser. Answers once Chrome is running (usually 2-15 s).
   *
   * Errors carry the server's `code`: `PROFILE_IN_USE` (409), `PROFILE_NOT_FOUND` (404),
   * `PROFILE_NAME_TAKEN` (409), `BROWSER_START_FAILED` (502), `PROXY_NOT_CONFIGURED` (503),
   * `PROXY_NOT_WORKING` (400: nothing answers through your proxy), `COUNTRY_NOT_AVAILABLE` (503),
   * `CITY_NOT_FOUND` (400), `CITY_BUSY` and `CITIES_NOT_AVAILABLE` (503), `INVALID_IDEMPOTENCY_KEY` (400), `IDEMPOTENCY_IN_PROGRESS` (409: the first launch with this key
   * is still starting; retry shortly).
   */
  async create(opts: CreateBrowserOpts = {}): Promise<Browser> {
    const projectId = opts.projectId ?? await this.defaultProjectId()
    const body: Record<string, unknown> = {}
    if (projectId !== undefined) body.projectId = projectId
    for (const key of ['country', 'city', 'proxy', 'profile', 'size', 'timeoutMinutes', 'solveCaptchas', 'viewport', 'fixedViewport', 'allowResizing', 'environment', 'agents', 'metadata'] as const) {
      if (opts[key] !== undefined) body[key] = opts[key]
    }
    const headers = opts.idempotencyKey !== undefined ? { 'Idempotency-Key': opts.idempotencyKey } : undefined
    const info = await this.client.post<BrowserInfo>('/api/browsers', body, CREATE_TIMEOUT_MS, headers)
    return new Browser(info, this)
  }

  /**
   * One page of browsers, running first, then newest. Filter by `status` and `metadata` labels;
   * `iterate()` follows every page.
   */
  async list(opts: ListBrowsersOpts = {}): Promise<Browser[]> {
    return (await this.listPage(opts)).browsers
  }

  /** One page of browsers and the cursor of the next (null on the last page). */
  async listPage(opts: ListBrowsersOpts = {}): Promise<BrowserPage> {
    const r = page<BrowserInfo>(await this.client.get(browserListPath(opts)), 'browsers')
    return { browsers: r.items.map(b => new Browser(b, this)), nextCursor: r.nextCursor }
  }

  /** Every browser, page after page: `for await (const b of lizard.browsers.iterate({ status: 'running' }))`. */
  iterate(opts: ListBrowsersOpts = {}): AsyncGenerator<Browser> {
    return followPages(opts.cursor, async cursor => {
      const p = await this.listPage({ ...opts, cursor })
      return { items: p.browsers, nextCursor: p.nextCursor }
    })
  }

  /** How many browsers run, and the account limit they count toward (browsers are sandboxes). */
  limits(opts: { projectId?: string } = {}): Promise<BrowserLimits> {
    return this.client.get(query('/api/browsers/limits', { projectId: opts.projectId }))
  }

  /** How a browser goes out now: mode, proxy, country and the exit IP (checked live). */
  getProxy(id: string): Promise<BrowserProxyInfo> {
    return this.client.get(`/api/browsers/${segment(id)}/proxy`)
  }

  /**
   * Change a running browser's proxy: exactly one of `{ rotate: true }`, `{ country }` (with `city`),
   * `{ mode: 'direct' }`, `{ proxy }`. Answers the browser as it is now. Open connections keep
   * their route. Errors: `BROWSER_NOT_RUNNING` (409), `NO_LIZARD_PROXY` (409, rotate without a
   * country), `PROXY_NOT_CONFIGURED` (503).
   */
  async setProxy(id: string, change: BrowserProxyChange): Promise<Browser> {
    const keys = Object.keys(change ?? {}).filter(k => (change as Record<string, unknown>)[k] !== undefined)
    if (keys.filter(k => k !== 'city').length !== 1 || (keys.includes('city') && !keys.includes('country'))) throw new TypeError('setProxy takes exactly one of { rotate: true }, { country } (with city), { mode: "direct" }, { proxy }')
    return new Browser(await this.client.patch<BrowserInfo>(`/api/browsers/${segment(id)}/proxy`, change), this)
  }

  /** A new residential IP in the same country, and city if it has one. */
  rotateProxy(id: string): Promise<Browser> {
    return this.setProxy(id, { rotate: true })
  }

  /** Files a running browser downloaded (finished ones), newest first. */
  async downloads(id: string): Promise<BrowserDownload[]> {
    const r = await this.client.get<{ files?: BrowserDownload[] }>(`/api/browsers/${segment(id)}/downloads`)
    return r?.files ?? []
  }

  /** A downloaded file's bytes. `DOWNLOAD_NOT_FOUND` (404) when there is none by that name. */
  download(id: string, name: string): Promise<Uint8Array> {
    return this.client.bytes(`/api/browsers/${segment(id)}/downloads/${segment(name)}`)
  }

  /**
   * Put a file (up to 25 MB) into a running browser's ~/Uploads. Answers its `path` there, for
   * Puppeteer's `uploadFile(path)` or CDP's `DOM.setFileInputFiles`. A string is sent as UTF-8.
   * Playwright needs no upload: `page.setInputFiles('input[type=file]', 'local.pdf')` sends a file of your machine.
   */
  async upload(id: string, name: string, data: Uint8Array | ArrayBuffer | string): Promise<BrowserUpload> {
    const { b64, size } = toBase64(data)
    if (size > BROWSER_UPLOAD_MAX_BYTES) throw new RangeError(`upload is ${size} bytes; at most ${BROWSER_UPLOAD_MAX_BYTES}`)
    return this.client.post(`/api/browsers/${segment(id)}/files`, { name, content: b64 })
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

  /** The cities of a country (`de`) a residential proxy can be in, by name. */
  async cities(country: string): Promise<string[]> {
    return (await this.client.get<{ cities?: string[] }>(query('/api/browsers/cities', { country })))?.cities ?? []
  }
}
