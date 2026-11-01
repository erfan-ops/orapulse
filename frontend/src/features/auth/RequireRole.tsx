import type { ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from './AuthProvider'

export function RequireRole({ children, role }: { children: ReactNode; role: 'admin' }) {
  const auth = useAuth()
  if (auth.loading) {
    return <main className="auth-page"><div className="auth-card" role="status">Checking your OraPulse session…</div></main>
  }
  if (!auth.user) return <Navigate to="/sign-in" replace />
  if (auth.user.role !== role) return <Navigate to="/" replace />
  return children
}
