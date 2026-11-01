import { Activity, KeyRound } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../features/auth/useAuth'
import { safeInternalPath } from '../features/auth/redirect'
import { ApiError } from '../api/client'

export function SignInPage() {
  const { login, error } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitting(true)
    setLocalError(null)
    try {
      await login(username, password)
      setPassword('')
      const redirectTo = safeInternalPath((location.state as { from?: unknown } | null)?.from)
      navigate(redirectTo ?? '/', { replace: true })
    } catch (cause) {
      const message = cause instanceof ApiError && [401, 403, 422].includes(cause.status)
        ? cause.message
        : 'Could not sign in. Check your credentials and try again.'
      setLocalError(message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="signin-title">
        <div className="auth-brand"><span><Activity size={20} /></span><strong>ora<span>pulse</span></strong></div>
        <p className="eyebrow">SECURE MONITORING CONSOLE</p>
        <h1 id="signin-title">Sign in</h1>
        <p className="auth-copy">Use your OraPulse account to continue to the monitoring workspace.</p>
        {(localError ?? error) && <div className="form-error" role="alert">{localError ?? error}</div>}
        <form className="form-stack" onSubmit={(event) => void submit(event)}>
          <label className="field"><span>Username</span><input autoComplete="username" required maxLength={128} value={username} onChange={(event) => setUsername(event.target.value)} /></label>
          <label className="field"><span>Password</span><input type="password" autoComplete="current-password" required maxLength={1024} value={password} onChange={(event) => setPassword(event.target.value)} /></label>
          <button className="primary-button" type="submit" disabled={submitting}><KeyRound size={16} />{submitting ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <p className="auth-footnote">Session credentials are held in a secure, HttpOnly cookie. OraPulse does not store your password in this browser.</p>
      </section>
    </main>
  )
}
