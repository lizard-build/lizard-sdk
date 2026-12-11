import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { ConnectionConfig } from './config'

// An agent with `lizard login` done should not need a second key for the SDK.
describe('the CLI sign-in', () => {
  const saved = { home: process.env.LIZARD_HOME, key: process.env.LIZARD_API_KEY }
  const signIn = (accessToken?: string) => {
    const home = mkdtempSync(join(tmpdir(), 'lizard-sdk-'))
    mkdirSync(join(home, '.lizard'))
    writeFileSync(join(home, '.lizard', 'config.json'), JSON.stringify(accessToken ? { credentials: { accessToken, userId: 'u', username: 'n' } } : {}))
    process.env.LIZARD_HOME = home
  }
  beforeEach(() => { delete process.env.LIZARD_API_KEY })
  afterEach(() => {
    if (saved.home === undefined) delete process.env.LIZARD_HOME; else process.env.LIZARD_HOME = saved.home
    if (saved.key === undefined) delete process.env.LIZARD_API_KEY; else process.env.LIZARD_API_KEY = saved.key
  })

  it('is used when no key is passed and LIZARD_API_KEY is unset, as a Bearer session', () => {
    signIn('eyJhbGciOi.session.token')
    const c = new ConnectionConfig()
    expect(c.headers.Authorization).toBe('Bearer eyJhbGciOi.session.token')
    expect(c.headers['X-API-Key']).toBeUndefined()
  })

  it('goes in X-API-Key when the CLI was signed in with an API key', () => {
    signIn('liz_from_cli')
    expect(new ConnectionConfig().headers['X-API-Key']).toBe('liz_from_cli')
  })

  it('never wins over LIZARD_API_KEY or a key passed in', () => {
    signIn('eyJhbGciOi.session.token')
    process.env.LIZARD_API_KEY = 'liz_env'
    expect(new ConnectionConfig().headers['X-API-Key']).toBe('liz_env')
    expect(new ConnectionConfig({ apiKey: 'passed' }).headers['X-API-Key']).toBe('passed')
  })

  it('without a sign-in the error names lizard login', () => {
    signIn()
    expect(() => new ConnectionConfig()).toThrow(/lizard login/)
  })
})
