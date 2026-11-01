import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { api, ApiError } from '../../api/client'
import type { AuthenticatedUser } from '../../api/client'

interface AuthContextValue {
  user: AuthenticatedUser | null
  csrfToken: string | null
  loading: boolean
  error: string | null
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
  refresh: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

function safeError(error: unknown): string {
  if (error instanceof ApiError && [401, 403, 422].includes(error.status)) return error.message
  return 'Authentication service is unavailable. Try again shortly.'
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthenticatedUser | null>(null)
  const [csrfToken, setCsrfToken] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      const current = await api.getCurrentUser()
      setUser(current)
      setCsrfToken(current.csrf_token)
      setError(null)
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) {
        setUser(null)
        setCsrfToken(null)
        setError(null)
      } else {
        setUser(null)
        setCsrfToken(null)
        setError(safeError(cause))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true

    async function hydrateSession() {
      try {
        const current = await api.getCurrentUser()
        if (!active) return
        setUser(current)
        setCsrfToken(current.csrf_token)
        setError(null)
      } catch (cause) {
        if (!active) return
        setUser(null)
        setCsrfToken(null)
        setError(cause instanceof ApiError && cause.status === 401 ? null : safeError(cause))
      } finally {
        if (active) setLoading(false)
      }
    }

    void hydrateSession()
    return () => {
      active = false
    }
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    setError(null)
    try {
      const current = await api.login(username, password)
      setUser(current)
      setCsrfToken(current.csrf_token)
    } catch (cause) {
      setUser(null)
      setCsrfToken(null)
      setError(safeError(cause))
      throw cause
    }
  }, [])

  const logout = useCallback(async () => {
    if (!csrfToken) throw new Error('Your session needs to be refreshed before signing out.')
    await api.logout(csrfToken)
    setUser(null)
    setCsrfToken(null)
    setError(null)
  }, [csrfToken])

  const value = useMemo(
    () => ({ user, csrfToken, loading, error, login, logout, refresh }),
    [user, csrfToken, loading, error, login, logout, refresh],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside AuthProvider')
  return value
}
