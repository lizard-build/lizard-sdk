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

  it('keeps 0 and false, which mean "no limit" and "off"', async () => {
    const calls = stub([{ status: 201, body: browser }])
    await new Lizard(opts).browsers.create({ timeoutMinutes: 0, solveCaptchas: false })
    expect(calls[0].body).toEqual({ timeoutMinutes: 0, solveCaptchas: false })
  })

  it("puts new browsers and profiles in the client's project", async () => {
    const calls = stub([{ body: [{ id: 'p_abc', name: 'My Project', slug: 'my-project' }] }, { status: 201, body: browser }, { status: 201, body: { id: 'bprof_2', name: 'x' } }])
    const lizard = new Lizard({ ...opts, apiUrl: 'https://browsers-project.invalid', project: 'my-project' })
    await lizard.browsers.create()
    await lizard.browsers.profiles.create()
    expect(calls[1].body).toEqual({ projectId: 'p_abc' })
    expect(calls[2].body).toEqual({ projectId: 'p_abc' })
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
