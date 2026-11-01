import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from './AuthProvider'

export function RequireAuth({ children }: { children: ReactNode }) {
  const auth = useAuth()
  const location = useLocation()

  if (auth.loading) {
    return <main className="auth-page"><div className="auth-card" role="status">Checking your OraPulse session…</div></main>
  }
  if (!auth.user) return <Navigate to="/sign-in" replace state={{ from: location.pathname }} />
  return children
}
