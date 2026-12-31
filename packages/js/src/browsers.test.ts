/** lizard.browsers with fetch stubbed: what goes out, what comes back. No network. */
import { inspect } from 'node:util'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Browser, ConflictError, Lizard, LizardError, NotFoundError } from './index'

const opts = { apiKey: 'liz_secret_key', apiUrl: 'https://test.invalid' }
const CDP = 'wss://browsers.test.invalid/cdp?token=cdp-token-123'
const LIVE = 'https://browsers.test.invalid/live?token=live-token-456'
const browser = {
  id: 'brw_1', status: 'running', region: 'us-east-1', size: 'medium', country: 'us', proxy: null,
  profileId: 'bprof_1', profileName: 'calm-otter', solveCaptchas: true, viewport: null,
  cdpUrl: CDP, liveUrl: LIVE, createdAt: '2026-12-21T00:00:00Z', stoppedAt: null, expiresAt: null, pricePerHour: 0.05,
}

function stub(responses: Array<{ status?: number; body: unknown }>) {
  const calls: Array<{ url: string; method: string; body: any; signal?: AbortSignal }> = []
  let i = 0
  vi.stubGlobal('fetch', vi.fn(async (url: any, init?: RequestInit) => {
    calls.push({ url: String(url), method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined, signal: init?.signal ?? undefined })
    const r = responses[Math.min(i++, responses.length - 1)]
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { 'Content-Type': 'application/json' } })
  }))
  return calls
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('lizard.browsers', () => {
  it('creates a browser and stops it through the returned object', async () => {
    const calls = stub([{ status: 201, body: browser }, { body: { id: 'brw_1', status: 'stopped' } }])
    const b = await new Lizard(opts).browsers.create({ country: 'us', profile: 'new' })
    expect(b).toBeInstanceOf(Browser)
    expect(calls[0]).toMatchObject({ method: 'POST', url: 'https://test.invalid/api/browsers', body: { country: 'us', profile: 'new' } })
    expect(b.cdpUrl).toBe(CDP)
    expect(b.profileName).toBe('calm-otter')
    expect(await b.stop()).toEqual({ id: 'brw_1', status: 'stopped' })
    expect(b.status).toBe('stopped')
    expect(calls[1]).toMatchObject({ method: 'DELETE', url: 'https://test.invalid/api/browsers/brw_1' })
  })

  it('waits at least 150 s for a browser to start', async () => {
    const timeout = vi.spyOn(AbortSignal, 'timeout')
    stub([{ status: 201, body: browser }])
    await new Lizard({ ...opts, requestTimeoutMs: 1000 }).browsers.create()
    expect(timeout).toHaveBeenCalledWith(150_000)
  })

  it('sends the size, Big included', async () => {
    const calls = stub([{ status: 201, body: { ...browser, size: 'big' } }])
    const b = await new Lizard(opts).browsers.create({ size: 'big' })
    expect(calls[0].body).toEqual({ size: 'big' })
    expect(b.size).toBe('big')
  })

  it('keeps 0 and false, which mean "no limit" and "off"', async () => {
    const calls = stub([{ status: 201, body: browser }])
    await new Lizard(opts).browsers.create({ timeoutMinutes: 0, solveCaptchas: false })
    expect(calls[0].body).toEqual({ timeoutMinutes: 0, solveCaptchas: false })
  })

  it('names an environment only when given one', async () => {
    const calls = stub([{ status: 201, body: browser }, { status: 201, body: browser }])
    await new Lizard(opts).browsers.create({ environment: 'staging' })
    await new Lizard(opts).browsers.create({})
    expect(calls.map(c => c.body)).toEqual([{ environment: 'staging' }, {}])
  })

  it('sends the agents it is given, an empty list too', async () => {
    const calls = stub([{ status: 201, body: browser }, { status: 201, body: browser }])
    await new Lizard(opts).browsers.create({ agents: ['claude'] })
    await new Lizard(opts).browsers.create({ agents: [] })
    expect(calls.map(c => c.body)).toEqual([{ agents: ['claude'] }, { agents: [] }])
  })

  it('sends the viewport switches, and a null country as "no proxy"', async () => {
    const calls = stub([{ status: 201, body: { ...browser, country: null, fixedViewport: false, allowResizing: true } }])
    const b = await new Lizard(opts).browsers.create({ country: null, profile: 'linkedin', fixedViewport: false, allowResizing: true })
    expect(calls[0].body).toEqual({ country: null, profile: 'linkedin', fixedViewport: false, allowResizing: true })
    expect(b.fixedViewport).toBe(false)
    expect(b.allowResizing).toBe(true)
    await new Lizard(opts).browsers.create({ profile: 'linkedin' })
    expect(calls[1].body).toEqual({ profile: 'linkedin' })
  })

  it("puts new browsers and profiles in the client's project", async () => {
    const calls = stub([{ body: [{ id: 'p_abc', name: 'My Project', slug: 'my-project' }] }, { status: 201, body: browser }, { status: 201, body: { id: 'bprof_2', name: 'x' } }])
    const lizard = new Lizard({ ...opts, apiUrl: 'https://browsers-project.invalid', project: 'my-project' })
    await lizard.browsers.create()
    await lizard.browsers.profiles.create()
    expect(calls[1].body).toEqual({ projectId: 'p_abc' })
    expect(calls[2].body).toEqual({ projectId: 'p_abc' })
  })

  it("looks a profile name up in the client's project, or the one given; an id needs none", async () => {
    const prof = { id: 'bprof_1', name: 'shop' }
    const calls = stub([{ body: [{ id: 'p_abc', name: 'My Project', slug: 'my-project' }] }, { body: prof }])
    const { profiles } = new Lizard({ ...opts, apiUrl: 'https://browsers-names.invalid', project: 'my-project' }).browsers
    await profiles.get('shop')
    await profiles.rename('shop', 'shop-2')
    await profiles.delete('shop')
    await profiles.get('shop', { projectId: 'p2' })
    await profiles.get('bprof_1')
    expect(calls.slice(1).map(c => `${c.method} ${c.url.split('.invalid')[1]}`)).toEqual([
      'GET /api/browser-profiles/shop?projectId=p_abc', 'PATCH /api/browser-profiles/shop?projectId=p_abc',
      'DELETE /api/browser-profiles/shop?projectId=p_abc', 'GET /api/browser-profiles/shop?projectId=p2', 'GET /api/browser-profiles/bprof_1',
    ])
  })

  it('finds a profile whose name has a slash by its id; none is a NotFoundError', async () => {
    const calls = stub([{ body: { profiles: [{ id: 'bprof_7', name: 'team/shop' }], nextCursor: null } }, { body: { id: 'bprof_7', name: 'team/shop' } }, { body: { profiles: [], nextCursor: null } }])
    const { profiles } = new Lizard(opts).browsers
    await profiles.get('Team/shop')
    expect(calls.map(c => c.url)).toEqual(['https://test.invalid/api/browser-profiles?query=Team%2Fshop', 'https://test.invalid/api/browser-profiles/bprof_7'])
    const err = await profiles.delete('no/such').catch(e => e)
    expect(err).toBeInstanceOf(NotFoundError)
    expect([err.status, err.code, calls.length]).toEqual([404, 'PROFILE_NOT_FOUND', 3])
  })

  it("changes a profile's place; null means none", async () => {
    const calls = stub([{ body: { id: 'bprof_1', name: 'shop', country: 'de', city: 'Berlin', lastLocation: { mode: 'direct', country: null, city: null } } }])
    const { profiles } = new Lizard(opts).browsers
    expect((await profiles.update('bprof_1', { country: 'de', city: 'Berlin' })).lastLocation?.mode).toBe('direct')
    await profiles.update('bprof_1', { country: null })
    expect(calls.map(c => c.body)).toEqual([{ country: 'de', city: 'Berlin' }, { country: null }])
  })

  it('maps server error codes to SDK errors, with the server text only', async () => {
    stub([{ status: 409, body: { code: 'PROFILE_IN_USE', error: 'Profile calm-otter is in use' } }])
    const err = await new Lizard(opts).browsers.create({ profile: 'calm-otter' }).catch(e => e)
    expect(err).toBeInstanceOf(ConflictError)
    expect(err.code).toBe('PROFILE_IN_USE')
    expect(err.message).toBe('Profile calm-otter is in use')

    stub([{ status: 404, body: { code: 'PROFILE_NOT_FOUND', error: 'No profile named linkedin' } }])
    await expect(new Lizard(opts).browsers.create({ profile: 'linkedin' })).rejects.toBeInstanceOf(NotFoundError)

    stub([{ status: 503, body: { code: 'PROXY_NOT_CONFIGURED', error: 'Residential proxies are not available' } }])
    const unavailable = await new Lizard(opts).browsers.create({ country: 'de' }).catch(e => e)
    expect(unavailable).toBeInstanceOf(LizardError)
    expect(unavailable.code).toBe('PROXY_NOT_CONFIGURED')
    expect(unavailable.status).toBe(503)
    expect(String(unavailable)).not.toContain('liz_secret_key')
  })

  it('never shows the API key or the token URLs when a browser is printed', async () => {
    stub([{ body: { browsers: [browser] } }])
    const [b] = await new Lizard(opts).browsers.list()
    const shown = inspect(b, { depth: 5, showHidden: false })
    expect(shown).not.toContain('cdp-token-123')
    expect(shown).not.toContain('live-token-456')
    expect(shown).not.toContain('liz_secret_key')
    expect(JSON.stringify(b)).not.toContain('liz_secret_key')
    expect(Object.keys(b)).not.toContain('api')
  })

  it('URL-encodes ids and profile names', async () => {
    const calls = stub([{ body: browser }, { body: { id: 'bprof_1', name: 'a b' } }])
    await new Lizard(opts).browsers.get('../x?y')
    await new Lizard(opts).browsers.profiles.rename('my profile', 'linkedin')
    expect(calls[0].url).toBe('https://test.invalid/api/browsers/..%2Fx%3Fy')
    expect(calls[1]).toMatchObject({ method: 'PATCH', url: 'https://test.invalid/api/browser-profiles/my%20profile', body: { name: 'linkedin' } })
  })
})

describe('lizard.browsers: labels, pages, proxy, files, limits', () => {
  const DESK = 'https://browsers.test.invalid/vnc?token=desk-token-789'
  const full = { ...browser, desktopUrl: DESK, metadata: { job: 'crawl-42' }, durationSeconds: 125, browserCost: 0.0017 }

  /** Like stub(), also keeping headers; a response may be raw bytes. */
  function stubFull(responses: Array<{ status?: number; body?: unknown; bytes?: Uint8Array }>) {
    const calls: Array<{ url: string; method: string; body: any; headers: Headers }> = []
    let i = 0
    vi.stubGlobal('fetch', vi.fn(async (url: any, init?: RequestInit) => {
      calls.push({ url: String(url), method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined, headers: new Headers(init?.headers) })
      const r = responses[Math.min(i++, responses.length - 1)]
      if (r.bytes) return new Response(new Blob([new Uint8Array(r.bytes)]), { status: r.status ?? 200, headers: { 'Content-Type': 'application/octet-stream' } })
      return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { 'Content-Type': 'application/json' } })
    }))
    return calls
  }

  it('sends metadata and the Idempotency-Key header; reads the new fields', async () => {
    const calls = stubFull([{ body: full }])
    const b = await new Lizard(opts).browsers.create({ metadata: { job: 'crawl-42' }, idempotencyKey: 'crawl-42' })
    expect(calls[0].body).toEqual({ metadata: { job: 'crawl-42' } })
    expect(calls[0].headers.get('Idempotency-Key')).toBe('crawl-42')
    expect(b).toMatchObject({ desktopUrl: DESK, metadata: { job: 'crawl-42' }, durationSeconds: 125, browserCost: 0.0017 })
  })

  it('sends no Idempotency-Key unless asked; old servers without the new fields still work', async () => {
    const calls = stubFull([{ body: browser }])
    const b = await new Lizard(opts).browsers.create()
    expect(calls[0].headers.has('Idempotency-Key')).toBe(false)
    expect(b.metadata).toEqual({})
    expect(b.desktopUrl).toBeNull()
  })

  it('redacts desktopUrl when printed', async () => {
    stubFull([{ body: full }])
    const b = await new Lizard(opts).browsers.get('brw_1')
    expect(inspect(b)).not.toContain('desk-token-789')
  })

  it('list: status, repeated metadata, limit, cursor; listPage gives nextCursor', async () => {
    const calls = stubFull([{ body: { browsers: [full], nextCursor: 'C1' } }])
    const p = await new Lizard(opts).browsers.listPage({ status: 'running', metadata: { job: true, team: 'growth' }, limit: 5, cursor: 'C0' })
    const u = new URL(calls[0].url)
    expect(u.pathname).toBe('/api/browsers')
    expect(u.searchParams.get('status')).toBe('running')
    expect(u.searchParams.getAll('metadata')).toEqual(['job', 'team=growth'])
    expect(u.searchParams.get('limit')).toBe('5')
    expect(u.searchParams.get('cursor')).toBe('C0')
    expect(p.nextCursor).toBe('C1')
    expect(p.browsers[0]).toBeInstanceOf(Browser)
  })

  it('list reads an older plain array too', async () => {
    stubFull([{ body: [browser] }])
    expect((await new Lizard(opts).browsers.list()).map(b => b.id)).toEqual(['brw_1'])
  })

  it('iterate follows cursors to the end', async () => {
    const calls = stubFull([
      { body: { browsers: [browser], nextCursor: 'C1' } },
      { body: { browsers: [{ ...browser, id: 'brw_2' }], nextCursor: null } },
    ])
    const ids: string[] = []
    for await (const b of new Lizard(opts).browsers.iterate({ metadata: ['job=1'] })) ids.push(b.id)
    expect(ids).toEqual(['brw_1', 'brw_2'])
    expect(new URL(calls[1].url).searchParams.get('cursor')).toBe('C1')
    expect(new URL(calls[1].url).searchParams.getAll('metadata')).toEqual(['job=1'])
  })

  it('proxy: get, set (one change only), rotate updates the object', async () => {
    const info = { mode: 'lizard', country: 'us', proxy: 'lizard:us:x', exitIp: '203.0.113.7' }
    const calls = stubFull([{ body: full }, { body: info }, { body: { ...full, country: 'de', proxy: 'lizard:de:y' } }, { body: full }])
    const lizard = new Lizard(opts)
    const b = await lizard.browsers.get('brw_1')
    expect(await b.getProxy()).toEqual(info)
    await b.setProxy({ country: 'de' })
    expect(b.country).toBe('de')
    expect(calls[2]).toMatchObject({ method: 'PATCH', url: 'https://test.invalid/api/browsers/brw_1/proxy', body: { country: 'de' } })
    await b.rotateProxy()
    expect(calls[3].body).toEqual({ rotate: true })
    await expect(lizard.browsers.setProxy('brw_1', { rotate: true, country: 'de' } as any)).rejects.toThrow(/exactly one/)
    await expect(lizard.browsers.setProxy('brw_1', { city: 'Berlin' } as any)).rejects.toThrow(/exactly one/)
    await expect(lizard.browsers.setProxy('brw_1', { rotate: true, city: 'Berlin' } as any)).rejects.toThrow(/exactly one/)
    expect(calls).toHaveLength(4)
  })

  it('downloads, download (bytes) and upload (base64)', async () => {
    const files = [{ name: 'a b.pdf', size: 3, modifiedAt: '2026-12-21T00:00:00Z' }]
    const calls = stubFull([
      { body: { files } },
      { bytes: new Uint8Array([0, 255, 7]) },
      { status: 201, body: { path: '/root/Uploads/x.txt', name: 'x.txt', size: 5 } },
    ])
    const api = new Lizard(opts).browsers
    expect(await api.downloads('brw_1')).toEqual(files)
    expect([...await api.download('brw_1', 'a b.pdf')]).toEqual([0, 255, 7])
    expect(calls[1].url).toBe('https://test.invalid/api/browsers/brw_1/downloads/a%20b.pdf')
    expect(await api.upload('brw_1', 'x.txt', 'hello')).toEqual({ path: '/root/Uploads/x.txt', name: 'x.txt', size: 5 })
    expect(calls[2]).toMatchObject({ method: 'POST', url: 'https://test.invalid/api/browsers/brw_1/files', body: { name: 'x.txt', content: 'aGVsbG8=' } })
  })

  it('a missing download is a NotFoundError with its code', async () => {
    stubFull([{ status: 404, body: { code: 'DOWNLOAD_NOT_FOUND', error: 'No download named x' } }])
    const err = await new Lizard(opts).browsers.download('brw_1', 'x').catch(e => e)
    expect(err).toBeInstanceOf(NotFoundError)
    expect(err.code).toBe('DOWNLOAD_NOT_FOUND')
  })

  it('refuses an upload over 25 MB before sending it', async () => {
    const calls = stubFull([{ body: {} }])
    await expect(new Lizard(opts).browsers.upload('brw_1', 'big', new Uint8Array(25 * 1024 * 1024 + 1))).rejects.toThrow(/at most/)
    expect(calls).toHaveLength(0)
  })

  it('limits and profiles.list({ query }) + iterate', async () => {
    const lim = { running: 2, runningLimit: 20, unit: 'sandboxes', vcpuLimit: null }
    const prof = { id: 'bprof_1', name: 'shop', projectId: 'p1', region: 'us-east-1', createdAt: 'x', lastUsedAt: null, inUseBy: null }
    const calls = stubFull([
      { body: lim },
      { body: { profiles: [prof], nextCursor: 'P1' } },
      { body: { profiles: [{ ...prof, id: 'bprof_2' }], nextCursor: null } },
    ])
    const api = new Lizard(opts).browsers
    expect(await api.limits({ projectId: 'p1' })).toEqual(lim)
    expect(calls[0].url).toBe('https://test.invalid/api/browsers/limits?projectId=p1')
    const ids: string[] = []
    for await (const p of api.profiles.iterate({ query: 'sh', limit: 1 })) ids.push(p.id)
    expect(ids).toEqual(['bprof_1', 'bprof_2'])
    expect(calls[1].url).toBe('https://test.invalid/api/browser-profiles?query=sh&limit=1')
    expect(calls[2].url).toBe('https://test.invalid/api/browser-profiles?query=sh&limit=1&cursor=P1')
  })
})
