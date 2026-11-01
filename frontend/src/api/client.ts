export type HealthStatus = 'ok' | 'ready' | 'not_ready'
export type HealthCheck = 'ok' | 'not_configured' | 'unavailable'

export interface HealthResponse {
  status: HealthStatus
  checks: Record<string, HealthCheck> | null
}

const configuredBase = import.meta.env.VITE_API_BASE_URL
const baseUrl = (configuredBase ?? 'http://127.0.0.1:8000').replace(/\/+$/, '')

if (configuredBase) {
  let parsed: URL
  try {
    parsed = new URL(configuredBase)
  } catch {
    throw new Error('VITE_API_BASE_URL must be a valid HTTP(S) origin without credentials.')
  }
  if (
    !['http:', 'https:'].includes(parsed.protocol)
    || parsed.username
    || parsed.password
    || parsed.pathname !== '/'
    || parsed.search
    || parsed.hash
  ) {
    throw new Error('VITE_API_BASE_URL must be an HTTP(S) origin without credentials.')
  }
}

export class ApiError extends Error {
  readonly status: number
  readonly requestId: string | undefined

  constructor(message: string, status: number, requestId?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.requestId = requestId
  }
}

function isHealthResponse(body: unknown): body is HealthResponse {
  if (typeof body !== 'object' || body === null || !('status' in body) || !('checks' in body)) {
    return false
  }

  const value = body as Record<string, unknown>
  if (!['ok', 'ready', 'not_ready'].includes(String(value.status))) return false
  if (value.checks === null) return true
  if (typeof value.checks !== 'object' || Array.isArray(value.checks)) return false

  return Object.values(value.checks as Record<string, unknown>).every((check) =>
    ['ok', 'not_configured', 'unavailable'].includes(String(check)),
  )
}

async function getHealth(path: '/health/live' | '/health/ready'): Promise<HealthResponse> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })
  } catch {
    throw new ApiError('Cannot reach the OraPulse API.', 0)
  }

  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    throw new ApiError('The OraPulse API returned an invalid response.', response.status)
  }

  if (!isHealthResponse(payload)) {
    throw new ApiError('The OraPulse API returned an unexpected health response.', response.status)
  }

  if (!response.ok && !(response.status === 503 && payload.status === 'not_ready')) {
    throw new ApiError('The OraPulse API request failed.', response.status)
  }

  return payload
}

export const api = {
  getLiveness: (): Promise<HealthResponse> => getHealth('/health/live'),
  getReadiness: (): Promise<HealthResponse> => getHealth('/health/ready'),
}
