import { cleanup, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { OverviewPage } from '../../pages/OverviewPage'
import { renderWithQuery } from '../../test/renderApp'


describe('overview process readiness', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('shows that no central database has been configured instead of inventing monitor data', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: string | URL | Request) => {
        const url = String(input)
        if (url.endsWith('/health/live')) {
          return Response.json({ status: 'ok', checks: null })
        }
        return Response.json(
          { status: 'not_ready', checks: { central_database: 'not_configured' } },
          { status: 503 },
        )
      }),
    )

    renderWithQuery(<OverviewPage onRefresh={() => undefined} />)

    await waitFor(() => expect(screen.getByText('Central application database is not configured')).toBeInTheDocument())
    expect(screen.getByRole('heading', { name: 'Administrator summary' })).toBeInTheDocument()
    expect(screen.getByText(/Target registry, identity, and collection history are restricted/)).toBeInTheDocument()
    expect(screen.queryByText(/\b\d+(?:\.\d+)?%/)).not.toBeInTheDocument()
  })

  it('reports an unavailable API without disclosing transport details', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Simulated network failure')
      }),
    )

    renderWithQuery(<OverviewPage onRefresh={() => undefined} />)

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Cannot reach the OraPulse API.'))
    expect(screen.queryByText(/127\.0\.0\.1/)).not.toBeInTheDocument()
  })
})
