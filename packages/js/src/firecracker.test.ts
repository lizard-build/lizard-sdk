/**
 * The Firecracker sandbox contract: pid events, binary writes, port tokens, fork,
 * and the exec-based code runner. fetch is stubbed — no network.
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { Sandbox, type SnapshotScope } from './sandbox'
import { CodeSandbox } from './code-interpreter'
import { RUNNER_SOURCE } from './code-interpreter/runner'
import { ConflictError, LizardError } from './errors'

const opts = { apiKey: 'liz_test', apiUrl: 'https://api.fc.invalid' }

afterEach(() => { vi.unstubAllGlobals() })

const sse = (events: string[]) => new Response(events.map(e => e + '\n\n').join(''), {
  headers: { 'Content-Type': 'text/event-stream' },
})
const body = (fetch: { mock: { calls: any[][] } }, i = 0) => JSON.parse(String(fetch.mock.calls[i][1]?.body))

describe('exec onPid', () => {
  it('asks for the pid event and hands the pid over', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      ': operation x',
      'data: {"pid":1024}',
      'data: {"stream":"stdout","line":"a"}',
      'event: exit\ndata: {"exitCode":4}',
    ]))
    vi.stubGlobal('fetch', fetch)
    const pids: number[] = []
    const r = await new Sandbox({ sandboxId: 's', ...opts }).process.exec('echo a; exit 4', { onPid: p => pids.push(p) })
    expect(body(fetch).pidEvent).toBe(true)
    expect(pids).toEqual([1024])
    expect(r).toMatchObject({ stdout: 'a', exitCode: 4 })
  })

  it('does not ask for it without onPid', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => sse(['data: {"stream":"stdout","line":"a"}', 'event: exit\ndata: {"exitCode":0}']))
    vi.stubGlobal('fetch', fetch)
    await new Sandbox({ sandboxId: 's', ...opts }).process.exec('echo a', { onStdout: () => {} })
    expect(body(fetch).pidEvent).toBeUndefined()
  })
})

describe('exec completion', () => {
  it('fails a stream that ends without the exit event instead of reporting exit code 0', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => sse(['data: {"stream":"stdout","line":"partial"}'])))
    const err = await new Sandbox({ sandboxId: 's', ...opts }).process.exec('echo a', { onStdout: () => {} }).catch(e => e)
    expect(err).toBeInstanceOf(LizardError)
    expect(err.code).toBe('EXEC_STREAM_INCOMPLETE')
  })

  it('reports the exit event\'s truncated flag on a streaming exec', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      'data: {"stream":"stdout","line":"a"}',
      'event: exit\ndata: {"exitCode":0,"truncated":true}',
    ])))
    const r = await new Sandbox({ sandboxId: 's', ...opts }).process.exec('yes', { onStdout: () => {} })
    expect(r).toEqual({ stdout: 'a', stderr: '', exitCode: 0, truncated: true })
  })

  it('waits past the platform\'s exec timeout (150s by default) before aborting', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => new Response('{"stdout":"","stderr":"","exitCode":0}')))
    const timeout = vi.spyOn(AbortSignal, 'timeout')
    try {
      const sb = new Sandbox({ sandboxId: 's', ...opts })
      await sb.process.exec('sleep 100')
      await sb.process.exec('sleep 1', { timeoutMs: 5_000 })
      expect(timeout.mock.calls.map(c => c[0])).toEqual([165_000, 20_000])
    } finally { timeout.mockRestore() }
  })
})

describe('ports', () => {
  it('getHost keeps the access token; exposePort returns it', async () => {
    const answer = { hostname: 's-3000.sandbox.eu.onlizard.com', url: 'https://s-3000.sandbox.eu.onlizard.com/?lizard_token=tok', port: 3000, accessToken: 'tok' }
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify(answer))))
    const sb = new Sandbox({ sandboxId: 's', ...opts })
    expect(await sb.getHost(3000)).toBe(answer.hostname)
    expect(sb.accessToken).toBe('tok')
    expect(await sb.exposePort(3000)).toEqual(answer)
  })
})

describe('fork', () => {
  it('returns sandbox handles of the same class, and per-copy errors', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify([
      { sandbox: { sandboxId: 'f1', status: 'running', runtime: 'firecracker' } },
      { error: 'Sandbox limit reached' },
    ]), { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    const forks = await new CodeSandbox({ sandboxId: 's', ...opts }).fork({ count: 2 })
    expect(body(fetch)).toEqual({ count: 2, timeoutMs: 0 })
    expect(forks[0].sandbox).toBeInstanceOf(CodeSandbox)
    expect(forks[0].sandbox?.sandboxId).toBe('f1')
    expect(forks[0].info?.runtime).toBe('firecracker')
    expect(forks[1]).toEqual({ error: 'Sandbox limit reached' })
  })

  it('surfaces the volume conflict', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => new Response('{"error":"A sandbox with a volume attached cannot be forked"}', { status: 409 })))
    await expect(new Sandbox({ sandboxId: 's', ...opts }).fork()).rejects.toBeInstanceOf(ConflictError)
  })
})

describe('snapshot scope (deprecated)', () => {
  it('still takes scope and full but sends neither', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify({ id: 'snap1', scope: 'project' })))
    vi.stubGlobal('fetch', fetch)
    const scope: SnapshotScope = 'user'
    const saved = await new Sandbox({ sandboxId: 's', ...opts }).snapshot('base', { scope, full: true })
    expect(body(fetch)).toEqual({ name: 'base', poolSize: 5 })
    expect(saved.scope).toBe('project')
  })

  it('setSnapshotScope still sends the PATCH and returns the snapshot', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify({ id: 'snap1', scope: 'project' })))
    vi.stubGlobal('fetch', fetch)
    const saved = await Sandbox.setSnapshotScope('snap1', 'workspace', opts)
    expect(String(fetch.mock.calls[0][0])).toBe('https://api.fc.invalid/api/sandbox-snapshots/snap1')
    expect(fetch.mock.calls[0][1]?.method).toBe('PATCH')
    expect(body(fetch)).toEqual({ scope: 'workspace' })
    expect(saved).toEqual({ id: 'snap1', scope: 'project' })
  })
})

describe('account-wide snapshots', () => {
  it('sends accountWide only when it is given', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify({ id: 'snap1', scope: 'project', accountWide: true })))
    vi.stubGlobal('fetch', fetch)
    const sb = new Sandbox({ sandboxId: 's', ...opts })
    const saved = await sb.snapshot('base', { accountWide: true })
    expect(String(fetch.mock.calls[0][0])).toBe('https://api.fc.invalid/api/sandboxes/s/snapshot')
    expect(body(fetch)).toEqual({ name: 'base', poolSize: 5, accountWide: true })
    expect(saved.accountWide).toBe(true)
    await sb.snapshot('base', { accountWide: false })
    expect(body(fetch, 1)).toEqual({ name: 'base', poolSize: 5, accountWide: false })
    await sb.snapshot('base')
    expect(body(fetch, 2)).toEqual({ name: 'base', poolSize: 5 })
  })

  it('setSnapshotAccountWide PATCHes the snapshot', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify({ id: 'snap1', scope: 'project', accountWide: false })))
    vi.stubGlobal('fetch', fetch)
    const saved = await Sandbox.setSnapshotAccountWide('snap1', false, opts)
    expect(String(fetch.mock.calls[0][0])).toBe('https://api.fc.invalid/api/sandbox-snapshots/snap1')
    expect(fetch.mock.calls[0][1]?.method).toBe('PATCH')
    expect(body(fetch)).toEqual({ accountWide: false })
    expect(saved.accountWide).toBe(false)
  })

  it('surfaces ACCOUNT_SNAPSHOTS_NOT_ALLOWED with its code', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(
      JSON.stringify({ code: 'ACCOUNT_SNAPSHOTS_NOT_ALLOWED', error: 'Account-wide snapshots are not available on this account' }), { status: 403 })))
    const err = await Sandbox.setSnapshotAccountWide('snap1', true, opts).catch(e => e)
    expect(err).toBeInstanceOf(LizardError)
    expect(err.code).toBe('ACCOUNT_SNAPSHOTS_NOT_ALLOWED')
    expect(err.message).toContain('Account-wide snapshots')
  })

  it('restore passes another projectId through', async () => {
    const fetch = vi.fn(async (url: unknown, _init?: RequestInit) => String(url).includes('/api/sandbox-snapshots/')
      ? new Response(JSON.stringify({ id: 'snap1', projectId: 'p1', region: 'us-east-1', accountWide: true }))
      : new Response(JSON.stringify({ sandboxId: 'r1' }), { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    const sb = await Sandbox.restore('snap1', { ...opts, projectId: 'p2' })
    expect(body(fetch, 1)).toMatchObject({ snapshotId: 'snap1', projectId: 'p2', region: 'us-east-1' })
    expect(sb.sandboxId).toBe('r1')
    expect(body(fetch, 1)).not.toHaveProperty('size')
    await Sandbox.restore('snap1', { ...opts, size: 'large' })
    expect(body(fetch, 3)).toMatchObject({ snapshotId: 'snap1', projectId: 'p1', size: 'large' })
  })

  it('surfaces SNAPSHOT_SCOPE on a restore into another owner', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: unknown, _init?: RequestInit) => String(url).includes('/api/sandbox-snapshots/')
      ? new Response(JSON.stringify({ id: 'snap1', projectId: 'p1', region: 'us-east-1', accountWide: true }))
      : new Response(JSON.stringify({ code: 'SNAPSHOT_SCOPE', error: 'This snapshot cannot be restored in that project' }), { status: 403 })))
    const err = await Sandbox.restore('snap1', { ...opts, projectId: 'p9' }).catch(e => e)
    expect(err.code).toBe('SNAPSHOT_SCOPE')
    expect(err.status).toBe(403)
  })
})

describe('CodeSandbox', () => {
  it('boots the interpreter template', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response('{"sandboxId":"c1"}'))
    vi.stubGlobal('fetch', fetch)
    const sb = await CodeSandbox.create({ projectId: 'p1', ...opts })
    expect(body(fetch).template).toBe('interpreter')
    expect(sb).toBeInstanceOf(CodeSandbox)
  })

  it('runs code through exec and builds the Execution, joining split lines', async () => {
    const result = JSON.stringify({ type: 'result', mime: 'image/png', data: 'A'.repeat(50) })
    const parts = [result.slice(0, 20), result.slice(20, 40), result.slice(40)]
    const line = (o: unknown) => `data: ${JSON.stringify({ stream: 'stdout', line: JSON.stringify(o) })}`
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      line({ type: 'stdout', data: 'hi\n' }),
      line({ type: 'stderr', data: 'warn\n' }),
      ...parts.map((p, i) => line({ type: 'part', data: p, end: i === parts.length - 1 })),
      line({ type: 'error', name: 'ZeroDivisionError', message: 'division by zero', traceback: 'tb' }),
      line({ type: 'done', execution_count: 3 }),
      'event: exit\ndata: {"exitCode":0}',
    ]))
    vi.stubGlobal('fetch', fetch)
    const out: string[] = []
    const run = await new CodeSandbox({ sandboxId: 'c1', ...opts }).runCode('1/0', { envs: { A: '1' }, onStdout: d => out.push(d) })
    const sent = body(fetch)
    expect(sent.cmd.slice(0, 2)).toEqual(['python3', '-c'])
    expect(sent.cmd[2]).toBe(RUNNER_SOURCE)
    expect(JSON.parse(Buffer.from(sent.cmd[3], 'base64').toString())).toEqual({ action: 'run', code: '1/0', envs: { A: '1' }, timeout: 60, language: 'python' })
    expect(run.stdout).toBe('hi\n')
    expect(run.stderr).toBe('warn\n')
    expect(out).toEqual(['hi\n'])
    expect(run.results).toEqual([{ type: 'result', mime: 'image/png', data: 'A'.repeat(50) }])
    expect(run.error?.name).toBe('ZeroDivisionError')
    expect(run.executionCount).toBe(3)
  })

  it('throws when the runner cannot run', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      'data: {"stream":"stderr","line":"sh: python3: not found"}',
      'event: exit\ndata: {"exitCode":127}',
    ])))
    await expect(new CodeSandbox({ sandboxId: 'c1', ...opts }).runCode('1')).rejects.toBeInstanceOf(LizardError)
  })

  it('fails a run whose output was cut off at the exec limit instead of returning part of it', async () => {
    const line = (o: unknown) => `data: ${JSON.stringify({ stream: 'stdout', line: JSON.stringify(o) })}`
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      line({ type: 'stdout', data: 'x'.repeat(100) }),
      'event: exit\ndata: {"exitCode":0,"truncated":true}',
    ])))
    await expect(new CodeSandbox({ sandboxId: 'c1', ...opts }).runCode('print("x" * 10**7)')).rejects.toThrow('512 KiB')
  })

  it('names the exec limit when the very first event did not fit, instead of blaming python3', async () => {
    // One 1 MB print or a large chart: the only line is cut, so no event can be read.
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      `data: ${JSON.stringify({ stream: 'stdout', line: '{"type":"part","data":"' + 'x'.repeat(100) })}`,
      'event: exit\ndata: {"exitCode":0,"truncated":true}',
    ])))
    const run = new CodeSandbox({ sandboxId: 'c1', ...opts }).runCode('print("x" * 10**6)')
    await expect(run).rejects.toThrow('512 KiB')
    await expect(run).rejects.not.toThrow('python3')
  })

  it('fails a run that ended without its done event', async () => {
    const line = (o: unknown) => `data: ${JSON.stringify({ stream: 'stdout', line: JSON.stringify(o) })}`
    vi.stubGlobal('fetch', vi.fn(async (_url: unknown, _init?: RequestInit) => sse([
      line({ type: 'stdout', data: 'hi\n' }),
      'event: exit\ndata: {"exitCode":0}',
    ])))
    await expect(new CodeSandbox({ sandboxId: 'c1', ...opts }).runCode('1')).rejects.toThrow('before the run finished')
  })

  it('keeps the runner identical to the Python SDK copy', () => {
    const py = readFileSync(join(__dirname, '../../python/lizard/code_interpreter/_runner.py'), 'utf8')
    const src = py.slice(py.indexOf('r"""') + 4, py.lastIndexOf('"""'))
    expect(src).toBe(RUNNER_SOURCE)
  })
})

describe('internetAccess: false', () => {
  const create = (answer: Record<string, unknown>) => {
    const fetch = vi.fn(async (_url: unknown, init?: RequestInit) =>
      init?.method === 'DELETE' ? new Response('{}') : new Response(JSON.stringify(answer), { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    return fetch
  }

  it('is sent only when asked', async () => {
    const fetch = create({ sandboxId: 's1', internetAccess: true })
    await Sandbox.create({ projectId: 'p1', ...opts })
    expect(body(fetch)).not.toHaveProperty('internetAccess')
    const off = create({ sandboxId: 's2', internetAccess: false })
    const sb = await Sandbox.create({ projectId: 'p1', internetAccess: false, ...opts })
    expect(body(off).internetAccess).toBe(false)
    expect(sb.sandboxId).toBe('s2')
  })

  it('a server that ignored it gets its sandbox deleted, never handed over', async () => {
    const fetch = create({ sandboxId: 's3' })
    await expect(Sandbox.create({ projectId: 'p1', internetAccess: false, ...opts })).rejects.toThrow(LizardError)
    const del = fetch.mock.calls.find(([, init]) => init?.method === 'DELETE')
    expect(String(del?.[0])).toBe(`${opts.apiUrl}/api/sandboxes/s3`)
  })
})

describe('onTimeout', () => {
  it('is sent only when asked, on create and on setTimeout', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify({ sandboxId: 'o1', onTimeout: 'pause' }), { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    await Sandbox.create({ projectId: 'p1', ...opts })
    expect(body(fetch)).not.toHaveProperty('onTimeout')
    const sb = await Sandbox.create({ projectId: 'p1', onTimeout: 'pause', ...opts })
    expect(JSON.parse(String(fetch.mock.calls[1][1]?.body)).onTimeout).toBe('pause')
    await sb.setTimeout(7_200_000)
    await sb.setTimeout(7_200_000, { onTimeout: 'delete' })
    expect(String(fetch.mock.calls[2][0])).toBe(`${opts.apiUrl}/api/sandboxes/o1/timeout`)
    expect(JSON.parse(String(fetch.mock.calls[2][1]?.body))).toEqual({ timeoutMs: 7_200_000 })
    expect(JSON.parse(String(fetch.mock.calls[3][1]?.body))).toEqual({ timeoutMs: 7_200_000, onTimeout: 'delete' })
  })
})

describe('idleTimeoutMs', () => {
  it('is sent only when asked, on create and on setIdleTimeout', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify({ sandboxId: 'i1', idleTimeoutMs: 900_000 }), { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    await Sandbox.create({ projectId: 'p1', ...opts })
    expect(body(fetch)).not.toHaveProperty('idleTimeoutMs')
    const sb = await Sandbox.create({ projectId: 'p1', idleTimeoutMs: 900_000, ...opts })
    expect(JSON.parse(String(fetch.mock.calls[1][1]?.body)).idleTimeoutMs).toBe(900_000)
    await sb.setIdleTimeout(3_600_000)
    await sb.setIdleTimeout(null)
    expect(String(fetch.mock.calls[2][0])).toBe(`${opts.apiUrl}/api/sandboxes/i1/idle-timeout`)
    expect(JSON.parse(String(fetch.mock.calls[2][1]?.body))).toEqual({ idleTimeoutMs: 3_600_000 })
    expect(JSON.parse(String(fetch.mock.calls[3][1]?.body))).toEqual({ idleTimeoutMs: null })
  })
})

describe('allowedHosts', () => {
  it('is sent with no internet, and a server that ignored it gets its sandbox deleted', async () => {
    const ok = vi.fn(async (_url: unknown, _init?: RequestInit) =>
      new Response(JSON.stringify({ sandboxId: 'a1', internetAccess: false, allowedHosts: ['pypi.org'] }), { status: 201 }))
    vi.stubGlobal('fetch', ok)
    await Sandbox.create({ projectId: 'p1', allowedHosts: ['pypi.org'], ...opts })
    expect(body(ok)).toMatchObject({ internetAccess: false, allowedHosts: ['pypi.org'] })

    const old = vi.fn(async (_url: unknown, init?: RequestInit) =>
      init?.method === 'DELETE' ? new Response('{}') : new Response(JSON.stringify({ sandboxId: 'a2', internetAccess: false }), { status: 201 }))
    vi.stubGlobal('fetch', old)
    await expect(Sandbox.create({ projectId: 'p1', allowedHosts: ['pypi.org'], ...opts })).rejects.toThrow(/allowedHosts/)
    expect(old.mock.calls.some(([u, i]) => i?.method === 'DELETE' && String(u).endsWith('/api/sandboxes/a2'))).toBe(true)
  })
})

describe('memory pauses are off', () => {
  it('pause sends no memory choice, whatever is asked', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetch)
    await new Sandbox({ sandboxId: 's', ...opts }).pause({ full: true })
    await new Sandbox({ sandboxId: 's', ...opts }).pause({ memory: true })
    for (const call of fetch.mock.calls) expect(call[1]?.body).toBeUndefined()
  })
  it('schedule never sends keepMemory: true', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetch)
    await new Sandbox({ sandboxId: 's', ...opts }).schedule({ every: '5m', command: 'x', keepMemory: true })
    expect(body(fetch)).toEqual({ every: '5m', command: 'x' })
  })
  it('schedule once at a time and on a webhook', async () => {
    const fetch = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetch)
    await new Sandbox({ sandboxId: 's', ...opts }).schedule({ at: '14:30', timezone: 'Europe/Berlin', command: 'x' })
    await new Sandbox({ sandboxId: 's', ...opts }).schedule({ webhook: true, command: 'x' })
    expect(fetch.mock.calls.map((c) => JSON.parse(String(c[1]?.body)))).toEqual([{ at: '14:30', timezone: 'Europe/Berlin', command: 'x' }, { webhook: true, command: 'x' }])
  })
})
