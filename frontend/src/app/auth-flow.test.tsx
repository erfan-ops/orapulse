import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from './App'
import type { AuthenticatedUser, Target } from '../api/client'
import { AuthProvider } from '../features/auth/AuthProvider'
import { ThemeProvider } from '../features/theme/ThemeProvider'

const storedTarget: Target = {
  id: 'target-1',
  display_name: 'Development',
  host: 'db.example.invalid',
  port: 1521,
  service_name: 'devpdb',
  username: 'monitor',
  authentication_mode: 'password',
  enabled: true,
  has_credentials: true,
}

const admin: AuthenticatedUser = {
  authenticated: true,
  username: 'operator',
  role: 'admin',
  csrf_token: 'csrf-test-token',
}

function installApiMock(handler: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
    Promise.resolve(handler(String(input), init)),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderApp(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <ThemeProvider><AuthProvider><App /></AuthProvider></ThemeProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('authentication and target UI', () => {
  it('hydrates an existing session, signs in, and revokes it with CSRF proof', async () => {
    let loggedIn = false
    const requests: Array<{ url: string; init: RequestInit | undefined }> = []
    installApiMock((url, init) => {
      requests.push({ url, init })
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) {
        return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      }
      if (url.endsWith('/api/v1/auth/me')) {
        return loggedIn ? Response.json(admin) : Response.json({ detail: 'no session' }, { status: 401 })
      }
      if (url.endsWith('/api/v1/auth/login')) {
        expect(JSON.parse(String(init?.body))).toEqual({ username: 'operator', password: 'synthetic-login-password' })
        loggedIn = true
        return Response.json(admin)
      }
      if (url.endsWith('/api/v1/auth/logout')) {
        loggedIn = false
        return new Response(null, { status: 204 })
      }
      throw new Error(`Unexpected API request: ${url}`)
    })

    renderApp('/sign-in')
    await screen.findByLabelText('Username')
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'operator' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic-login-password' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Sign in' }).at(-1)!)

    await screen.findByRole('heading', { name: 'Overview.' })
    expect(screen.getByText('operator · admin')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await screen.findByRole('heading', { name: 'Sign in' })
    const logout = requests.find(({ url }) => url.endsWith('/api/v1/auth/logout'))
    expect(logout?.init?.method).toBe('POST')
    expect(new Headers(logout?.init?.headers).get('X-CSRF-Token')).toBe('csrf-test-token')
    expect(requests.every(({ init }) => init?.credentials === 'include')).toBe(true)
  })

  it('waits for session hydration before displaying the sign-in form', async () => {
    let resolveCurrentUser!: (response: Response) => void
    installApiMock((url) => {
      if (url.endsWith('/api/v1/auth/me')) {
        return new Promise<Response>((resolve) => { resolveCurrentUser = resolve })
      }
      throw new Error(`Unexpected API request: ${url}`)
    })

    renderApp('/sign-in')
    expect(screen.getByText('Checking your OraPulse session…')).toHaveAttribute('role', 'status')
    expect(screen.queryByLabelText('Username')).not.toBeInTheDocument()

    resolveCurrentUser(Response.json({ detail: 'no session' }, { status: 401 }))
    expect(await screen.findByLabelText('Username')).toBeInTheDocument()
  })

  it('denies a Viewer direct navigation to the Admin target page', async () => {
    let targetListRequested = false
    installApiMock((url) => {
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) {
        return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      }
      if (url.endsWith('/api/v1/auth/me')) {
        return Response.json({ ...admin, username: 'viewer', role: 'viewer' })
      }
      if (url.endsWith('/api/v1/databases')) {
        targetListRequested = true
        return Response.json([])
      }
      throw new Error(`Unexpected API request: ${url}`)
    })

    renderApp('/databases')

    await screen.findByRole('heading', { name: 'Overview.' })
    expect(screen.queryByRole('link', { name: /Databases/ })).not.toBeInTheDocument()
    expect(targetListRequested).toBe(false)
  })

  it('creates targets with enabled state, omits unchanged passwords on edit, and shows only safe connection results', async () => {
    const requests: Array<{ url: string; init: RequestInit | undefined }> = []
    const fetchMock = installApiMock((url, init) => {
      requests.push({ url, init })
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) {
        return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      }
      if (url.endsWith('/api/v1/auth/me')) return Response.json(admin)
      if (url.endsWith('/api/v1/databases') && init?.method === undefined) return Response.json([storedTarget])
      if (url.endsWith('/api/v1/databases') && init?.method === 'POST') {
        return Response.json({ ...storedTarget, id: 'target-2', display_name: 'New target' }, { status: 201 })
      }
      if (url.endsWith('/api/v1/databases/target-1') && init?.method === 'PATCH') {
        return Response.json({ ...storedTarget, display_name: 'Updated development' })
      }
      if (url.endsWith('/api/v1/databases/target-1/test')) {
        return Response.json({
          success: false,
          latency_ms: 3,
          database_name: null,
          service_name: null,
          instance_name: null,
          error_category: 'authentication',
        })
      }
      throw new Error(`Unexpected API request: ${url}`)
    })

    renderApp('/databases')
    await screen.findByRole('heading', { name: 'Registered databases' })
    const row = await screen.findByRole('row', { name: /Development/ })
    expect(within(row).getByText('Stored securely')).toBeInTheDocument()
    expect(within(row).queryByText('test-only-target-password')).not.toBeInTheDocument()

    fireEvent.click(within(row).getByRole('button', { name: 'Test' }))
    expect(await within(row).findByRole('status')).toHaveTextContent('Connection failed (authentication).')

    fireEvent.click(within(row).getByRole('button', { name: 'Edit Development' }))
    await screen.findByRole('heading', { name: 'Edit database' })
    expect(screen.getByLabelText('Password (leave blank to keep existing)')).toHaveValue('')
    fireEvent.change(screen.getByLabelText('Display name'), { target: { value: 'Updated development' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/api/v1/databases/target-1'),
      expect.objectContaining({ method: 'PATCH' }),
    ))
    const patch = requests.find(({ url, init }) => url.endsWith('/api/v1/databases/target-1') && init?.method === 'PATCH')
    const patchBody = JSON.parse(String(patch?.init?.body)) as Record<string, unknown>
    expect(patchBody).not.toHaveProperty('password')
    expect(patchBody).toMatchObject({ display_name: 'Updated development', enabled: true })
    expect(new Headers(patch?.init?.headers).get('X-CSRF-Token')).toBe('csrf-test-token')

    fireEvent.click(screen.getByRole('button', { name: 'Add database' }))
    fireEvent.change(screen.getByLabelText('Display name'), { target: { value: 'New target' } })
    fireEvent.change(screen.getByLabelText('Host'), { target: { value: 'new-db.example.invalid' } })
    fireEvent.change(screen.getByLabelText('Service name'), { target: { value: 'newpdb' } })
    fireEvent.change(screen.getByLabelText('Database username'), { target: { value: 'monitor' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic-target-secret' } })
    fireEvent.click(screen.getByRole('button', { name: 'Register database' }))

    await waitFor(() => expect(requests.some(({ url, init }) => url.endsWith('/api/v1/databases') && init?.method === 'POST')).toBe(true))
    const post = requests.find(({ url, init }) => url.endsWith('/api/v1/databases') && init?.method === 'POST')
    expect(JSON.parse(String(post?.init?.body))).toMatchObject({
      display_name: 'New target',
      password: 'synthetic-target-secret',
      enabled: true,
    })
    expect(new Headers(post?.init?.headers).get('X-CSRF-Token')).toBe('csrf-test-token')
  })
})
