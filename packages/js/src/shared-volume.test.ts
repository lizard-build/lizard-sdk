import { afterEach, expect, it, vi } from 'vitest'
import { ConflictError, SharedVolume } from './index'

const auth = { apiKey: 'liz_test', apiUrl: 'https://api.test' }
const reply = (status: number, body: unknown) => {
  const f = vi.fn(async (_url: string, _init: RequestInit) => new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', f)
  return () => f.mock.calls.map(([url, init]) => [init.method, url, init.body ? JSON.parse(init.body as string) : undefined])
}
afterEach(() => vi.unstubAllGlobals())

it('create names us-east-1 unless told otherwise', async () => {
  const calls = reply(201, { id: 'svol1' })
  await SharedVolume.create('p1', 'team', { sizeGb: 20, ...auth })
  expect(calls()).toEqual([['POST', 'https://api.test/api/shared-volumes', { projectId: 'p1', name: 'team', sizeGb: 20, region: 'us-east-1' }]])
})

it('attaches, detaches, lists and deletes', async () => {
  const calls = reply(200, { volumes: [{ id: 'svol1' }] })
  await SharedVolume.attach('svol1', 'sb/1', { path: '/mnt/team', readOnly: true, ...auth })
  await SharedVolume.detach('svol1', 'sb/1', auth)
  expect(await SharedVolume.list('p1', auth)).toEqual([{ id: 'svol1' }])
  await SharedVolume.delete('svol1', auth)
  expect(calls()).toEqual([
    ['POST', 'https://api.test/api/sandboxes/sb%2F1/shared-volumes', { volumeId: 'svol1', path: '/mnt/team', readOnly: true }],
    ['DELETE', 'https://api.test/api/sandboxes/sb%2F1/shared-volumes/svol1', undefined],
    ['GET', 'https://api.test/api/shared-volumes?projectId=p1', undefined],
    ['DELETE', 'https://api.test/api/shared-volumes/svol1', undefined],
  ])
})

it('a volume in use throws ConflictError', async () => {
  reply(409, { error: 'Detach it from 1 sandbox first (sb1)', code: 'SHARED_VOLUME_IN_USE' })
  await expect(SharedVolume.delete('svol1', auth)).rejects.toBeInstanceOf(ConflictError)
})
