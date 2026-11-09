import { Activity, ArrowUpRight, BellRing, ChevronDown, Database, LogOut, Moon, Shield, Sun, X } from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { DataFreshness } from '../components/DataFreshness'
import { useAuthenticationExpiry } from '../features/auth/useAuthenticationExpiry'
import { useAuth } from '../features/auth/useAuth'
import { RequireRole } from '../features/auth/RequireRole'
import { safeInternalPath } from '../features/auth/redirect'
import { DatabaseScope } from '../features/databases/DatabaseScope'
import { useApiLiveness, useApiReadiness } from '../features/overview/useHealth'
import { useTheme } from '../features/theme/ThemeProvider'
import { OverviewPage } from '../pages/OverviewPage'
import { SignInPage } from '../pages/SignInPage'

// Route-level splitting keeps ECharts and Admin forms out of the initial overview bundle.
const TargetsPage = lazy(() => import('../features/targets/TargetsPage').then((module) => ({ default: module.TargetsPage })))
const DatabaseDashboardPage = lazy(() => import('../features/metrics/DatabaseDashboardPage').then((module) => ({ default: module.DatabaseDashboardPage })))
const AlertsPage = lazy(() => import('../features/alerts/AlertsPage').then((module) => ({ default: module.AlertsPage })))

function HealthDot() {
  const liveness = useApiLiveness()
  const readiness = useApiReadiness()
  const status = liveness.isError || readiness.isError
    ? 'unavailable'
    : liveness.data?.status === 'ok' && readiness.data?.status === 'ready'
      ? 'operational'
      : liveness.data?.status === 'ok'
        ? 'setup'
        : 'checking'
  const title = {
    operational: 'API and central database responding',
    setup: 'API responding; database needs setup',
    checking: 'Checking application health',
    unavailable: 'Could not confirm application health',
  }[status]

  return <span className={`sidebar-health sidebar-health--${status}`}><span className="status-indicator" />{title}</span>
}

function SessionCheck() {
  return <main className="auth-page"><div className="auth-card" role="status">Checking your OraPulse session…</div></main>
}

function SignInRedirect() {
  const location = useLocation()
  return <Navigate to="/sign-in" replace state={{ from: safeInternalPath(`${location.pathname}${location.search}${location.hash}`) }} />
}

function SignInSuccessRedirect() {
  const location = useLocation()
  const destination = safeInternalPath((location.state as { from?: unknown } | null)?.from)
  return <Navigate to={destination ?? '/'} replace />
}

function SignOutButton({ compact = false, closeMenu }: { compact?: boolean; closeMenu?: () => void }) {
  const auth = useAuth()
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)

  async function signOut() {
    setError(null)
    try {
      await auth.logout()
      closeMenu?.()
      navigate('/sign-in', { replace: true })
    } catch {
      setError('Could not sign out. Refresh the session and try again.')
    }
  }

  return <>
    <button className={compact ? 'icon-button' : 'secondary-button'} type="button" onClick={() => void signOut()} aria-label={compact ? 'Sign out' : undefined} title={compact ? 'Sign out' : undefined}>
      <LogOut size={15} />{compact ? null : 'Sign out'}
    </button>
    {error && <span className="signout-error" role="alert">{error}</span>}
  </>
}

function Shell() {
  const [menuOpen, setMenuOpen] = useState(false)
  const [isMobileNavigation, setIsMobileNavigation] = useState(false)
  const [selectedDatabaseId, setSelectedDatabaseId] = useState('')
  const [comparisonIds, setComparisonIds] = useState<string[]>([])
  const previousPrincipal = useRef<string | null | undefined>(undefined)
  const queryClient = useQueryClient()
  const auth = useAuth()
  const { theme, toggleTheme } = useTheme()
  const navigate = useNavigate()
  const location = useLocation()
  useAuthenticationExpiry()

  useEffect(() => {
    if (auth.loading) return
    const principal = auth.user ? `${auth.user.username}:${auth.user.role}` : null
    if (previousPrincipal.current === principal) return
    if (previousPrincipal.current !== undefined) {
      setSelectedDatabaseId('')
      setComparisonIds([])
      void queryClient.cancelQueries({ queryKey: ['metric-history'] })
      void queryClient.cancelQueries({ queryKey: ['overview'] })
      void queryClient.cancelQueries({ queryKey: ['diagnostics'] })
      void queryClient.cancelQueries({ queryKey: ['alerts'] })
      queryClient.removeQueries({ queryKey: ['metric-history'] })
      queryClient.removeQueries({ queryKey: ['targets'] })
      queryClient.removeQueries({ queryKey: ['overview'] })
      queryClient.removeQueries({ queryKey: ['diagnostics'] })
      queryClient.removeQueries({ queryKey: ['alerts'] })
      queryClient.removeQueries({ queryKey: ['alert-target-rules'] })
    }
    previousPrincipal.current = principal
  }, [auth.loading, auth.user, queryClient])

  useEffect(() => {
    const media = window.matchMedia?.('(max-width: 760px)')
    if (!media) return
    const updateMobileNavigation = () => setIsMobileNavigation(media.matches)
    updateMobileNavigation()
    media.addEventListener('change', updateMobileNavigation)
    return () => media.removeEventListener('change', updateMobileNavigation)
  }, [])

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['health'] })
    void queryClient.invalidateQueries({ queryKey: ['targets'] })
    void queryClient.invalidateQueries({ queryKey: ['metric-history'] })
    void queryClient.invalidateQueries({ queryKey: ['overview'] })
    void queryClient.invalidateQueries({ queryKey: ['diagnostics'] })
    void queryClient.invalidateQueries({ queryKey: ['alerts'] })
  }, [queryClient])
  const handleDashboardDatabaseSelect = useCallback((databaseId: string) => {
    setSelectedDatabaseId(databaseId)
    if (!databaseId) return
    setComparisonIds((previous) => previous.includes(databaseId)
      ? previous.filter((id) => id !== databaseId)
      : previous)
  }, [])
  const handleComparisonChange = useCallback((databaseIds: string[]) => {
    setComparisonIds(databaseIds.filter((id) => id !== selectedDatabaseId).slice(0, 2))
  }, [selectedDatabaseId])
  const handleScopeSelect = useCallback((databaseId: string) => {
    setSelectedDatabaseId(databaseId)
    if (databaseId) navigate(`/databases/${encodeURIComponent(databaseId)}`)
    else if (location.pathname.startsWith('/databases/')) navigate('/')
  }, [location.pathname, navigate])

  return (
    <div className="app-shell">
      <aside id="primary-navigation" className={`sidebar ${menuOpen ? 'sidebar--open' : ''}`} aria-label="Primary navigation" aria-hidden={isMobileNavigation && !menuOpen}>
        <div className="sidebar__brand-row">
          <Link to="/" className="brand" onClick={() => setMenuOpen(false)} aria-label="OraPulse overview">
            <span className="brand__mark"><Activity size={18} strokeWidth={2.2} /></span>
            <span className="brand__word">ora<span>pulse</span></span>
          </Link>
          <button className="icon-button sidebar__dismiss" onClick={() => setMenuOpen(false)} aria-label="Close navigation drawer"><X size={18} /></button>
        </div>

        <div className="sidebar__workspace">
          <div className="workspace-avatar">O</div>
          <div className="workspace-copy"><strong>OraPulse</strong><span>Monitoring workspace</span></div>
          <ChevronDown className="workspace-chevron" size={14} aria-hidden="true" />
        </div>

        <div className="nav-section">
          <p className="nav-section__label">MONITOR</p>
          <nav className="nav-list" aria-label="Monitor">
            <NavLink to="/" end className={({ isActive }) => `nav-item ${isActive ? 'nav-item--active' : ''}`} onClick={() => setMenuOpen(false)}>
              <Activity size={17} /><span>Overview</span><span className="nav-item__key">01</span>
            </NavLink>
            {auth.user && <NavLink to="/alerts" className={({ isActive }) => `nav-item ${isActive ? 'nav-item--active' : ''}`} onClick={() => setMenuOpen(false)}>
              <BellRing size={17} /><span>Alerts</span><span className="nav-item__key">02</span>
            </NavLink>}
            {auth.user?.role === 'admin' && <NavLink to="/databases" className={({ isActive }) => `nav-item ${isActive ? 'nav-item--active' : ''}`} onClick={() => setMenuOpen(false)}>
              <Database size={17} /><span>Databases</span><span className="nav-item__key">03</span>
            </NavLink>}
            <span className="nav-item nav-item--disabled" title="User management is not implemented yet" aria-disabled="true">
              <Shield size={17} /><span>Access control</span><span className="nav-item__later">Later</span>
            </span>
          </nav>
        </div>

        <div className="sidebar__bottom">
          <div className="sidebar__connection"><span className="sidebar__connection-icon"><Activity size={16} /></span><div className="sidebar__connection-copy"><strong>Live status</strong><HealthDot /></div><span className="pulse-ring" aria-hidden="true" /></div>
          <div className="sidebar__footer"><span>SECURE WORKSPACE</span><span className="sidebar__version">v0.2</span></div>
        </div>
      </aside>

      {menuOpen && <button className="mobile-scrim" onClick={() => setMenuOpen(false)} aria-label="Close menu" />}

      <main className="main-column" onClick={() => { if (menuOpen) setMenuOpen(false) }}>
        <header className="topbar">
          <div className="topbar__breadcrumbs"><button className="icon-button topbar__menu" aria-expanded={menuOpen} aria-controls="primary-navigation" onClick={() => setMenuOpen((open) => !open)} aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}><span className="hamburger"><i /><i /><i /></span></button><span className="breadcrumb-muted">OraPulse</span><span className="breadcrumb-separator">/</span><span className="breadcrumb-current">Monitoring</span></div>
          <div className="topbar__right">
            {auth.user && auth.user.role === 'admin' && <DatabaseScope
              selectedDatabaseId={selectedDatabaseId}
              setSelectedDatabaseId={setSelectedDatabaseId}
              comparisonIds={comparisonIds}
              onComparisonChange={handleComparisonChange}
              onDatabaseSelect={handleScopeSelect}
            />}
            <DataFreshness sourceAvailable={false} />
            <button className="icon-button theme-toggle" type="button" onClick={toggleTheme} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`} title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}>
              {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
            </button>
            {auth.user ? <><span className="connection-summary"><span className="status-indicator status-indicator--muted" /> {auth.user.username} · {auth.user.role}</span><SignOutButton compact /></> : <button className="secondary-button" type="button" onClick={() => navigate('/sign-in', { state: { from: safeInternalPath(`${location.pathname}${location.search}${location.hash}`) } })}>Sign in</button>}
          </div>
        </header>

        <div className="page-container">
          <Suspense fallback={<SessionCheck />}>
            <Routes>
              <Route path="/sign-in" element={auth.loading ? <SessionCheck /> : auth.user ? <SignInSuccessRedirect /> : <SignInPage />} />
              <Route path="/" element={auth.loading ? <SessionCheck /> : auth.user ? <OverviewPage onRefresh={refresh} canManageDatabases={auth.user.role === 'admin'} /> : <SignInRedirect />} />
              <Route path="/databases" element={<RequireRole role="admin"><TargetsPage /></RequireRole>} />
              <Route path="/alerts" element={auth.loading ? <SessionCheck /> : auth.user ? <AlertsPage /> : <SignInRedirect />} />
              <Route path="/databases/:databaseId" element={auth.loading ? <SessionCheck /> : auth.user ? <DatabaseDashboardPage comparisonIds={comparisonIds} onDatabaseSelect={handleDashboardDatabaseSelect} /> : <SignInRedirect />} />
              <Route path="*" element={<div className="not-found"><h1>Page not found.</h1><Link to="/">Back to overview <ArrowUpRight size={15} /></Link></div>} />
            </Routes>
          </Suspense>
          <footer className="page-footer"><span>ORAPULSE · ORACLE OBSERVABILITY</span><span>Live target connectivity and collector-worker status are not exposed by this API.</span></footer>
        </div>
      </main>
    </div>
  )
}


export default function App() {
  return <Shell />
}
