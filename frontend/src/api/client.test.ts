import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api } from './client'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('API client authentication and target contracts', () => {
  it('includes cookies on every request and sends CSRF proof on writes', async () => {
    const calls: Array<{ input: RequestInfo | URL; init: RequestInit | undefined }> = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ input, init })
      return Response.json({ authenticated: true })
    })
    vi.stubGlobal('fetch', fetchMock)

    await api.getCurrentUser()
    await api.logout('csrf-token')

    expect(calls[0]?.init).toEqual(expect.objectContaining({ credentials: 'include' }))
    expect(calls[1]?.init).toEqual(expect.objectContaining({
      credentials: 'include',
      method: 'POST',
    }))
    expect(new Headers(calls[1]?.init?.headers).get('X-CSRF-Token')).toBe('csrf-token')
  })

  it('sends target create and test requests with CSRF tokens and handles 204 deletes', async () => {
    const calls: Array<{ input: RequestInfo | URL; init: RequestInit | undefined }> = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ input, init })
      if (calls.length === 2) return new Response(null, { status: 204 })
      if (calls.length === 3) return Response.json({ success: true })
      return Response.json({ id: 'id', has_credentials: true })
    })
    vi.stubGlobal('fetch', fetchMock)

    await api.createTarget({
      display_name: 'Dev',
      host: 'db.example.invalid',
      port: 1521,
      service_name: 'devpdb',
      username: 'monitor',
      password: 'test-only-password',
      authentication_mode: 'password',
      enabled: true,
    }, 'csrf-token')
    await api.deleteTarget('target/id', 'csrf-token')
    await api.testTarget('target/id', 'csrf-token')

    const create = calls[0]
    expect(create?.input).toContain('/api/v1/databases')
    expect(JSON.parse(String(create?.init?.body))).toEqual(expect.objectContaining({
      password: 'test-only-password',
      enabled: true,
    }))
    expect(new Headers(create?.init?.headers).get('X-CSRF-Token')).toBe('csrf-token')

    const remove = calls[1]
    expect(remove?.input).toContain('/target%2Fid')
    expect(remove?.init?.method).toBe('DELETE')
    expect(new Headers(remove?.init?.headers).get('X-CSRF-Token')).toBe('csrf-token')

    const test = calls[2]
    expect(test?.init?.method).toBe('POST')
    expect(new Headers(test?.init?.headers).get('X-CSRF-Token')).toBe('csrf-token')
  })

  it('preserves diagnostic snapshot counts and the Top-SQL sort in continuation requests', async () => {
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      calls.push(String(input))
      return Response.json({})
    }))

    const cursor = {
      sampled_at: '2026-10-20T12:00:00.000000Z',
      run_id: 'a'.repeat(32),
      snapshot_count: 4,
      limit: 2,
      offset: 2,
    }
    await api.getSessions('db-a', cursor)
    await api.getTablespaces('db-a', cursor)
    await api.getTopSql('db-a', 'cpu_time_us', cursor)

    expect(calls).toHaveLength(3)
    for (const call of calls) {
      const params = new URL(call).searchParams
      expect(params.get('sampled_at')).toBe(cursor.sampled_at)
      expect(params.get('run_id')).toBe(cursor.run_id)
      expect(params.get('snapshot_count')).toBe('4')
      expect(params.get('limit')).toBe('2')
      expect(params.get('offset')).toBe('2')
    }
    expect(new URL(calls[2] ?? '').searchParams.get('sort_by')).toBe('cpu_time_us')
  })

  it('preserves safe API validation detail but redacts invalid secret-field messages', async () => {
    let payload: unknown = { detail: 'safe detail' }
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(payload, { status: 422 })))
    await expect(api.getCurrentUser()).rejects.toMatchObject({
      status: 422,
      message: 'safe detail',
    } satisfies Partial<ApiError>)

    payload = { detail: [{ loc: ['body', 'password'], msg: 'Invalid value' }] }
    await expect(api.getCurrentUser()).rejects.toMatchObject({
      status: 422,
      message: 'Invalid value',
    } satisfies Partial<ApiError>)
  })
})
