import { Activity, ArrowUpRight, ChevronDown, Database, Shield, X } from 'lucide-react'
import { useCallback, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, NavLink, Route, Routes } from 'react-router-dom'
import { useApiLiveness, useApiReadiness } from '../features/overview/useHealth'
import { OverviewPage } from '../pages/OverviewPage'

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

function App() {
  const [menuOpen, setMenuOpen] = useState(false)
  const queryClient = useQueryClient()
  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['health'] })
  }, [queryClient])

  return (
    <div className="app-shell">
      <aside className={`sidebar ${menuOpen ? 'sidebar--open' : ''}`} aria-label="Primary navigation">
        <div className="sidebar__brand-row">
          <Link to="/" className="brand" onClick={() => setMenuOpen(false)} aria-label="OraPulse overview">
            <span className="brand__mark"><Activity size={18} strokeWidth={2.2} /></span>
            <span className="brand__word">ora<span>pulse</span></span>
          </Link>
          <button className="icon-button sidebar__dismiss" onClick={() => setMenuOpen(false)} aria-label="Close navigation"><X size={18} /></button>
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
            <span className="nav-item nav-item--disabled" title="Target registry is planned for foundation phase 2" aria-disabled="true">
              <Database size={17} /><span>Databases</span><span className="nav-item__later">02</span>
            </span>
            <span className="nav-item nav-item--disabled" title="Authentication and access controls are planned for the security phase" aria-disabled="true">
              <Shield size={17} /><span>Access control</span><span className="nav-item__later">02</span>
            </span>
          </nav>
        </div>

        <div className="sidebar__bottom">
          <div className="sidebar__connection"><span className="sidebar__connection-icon"><Activity size={16} /></span><div className="sidebar__connection-copy"><strong>Live status</strong><HealthDot /></div><span className="pulse-ring" aria-hidden="true" /></div>
          <div className="sidebar__footer"><span>FOUNDATION PREVIEW</span><span className="sidebar__version">v0.1</span></div>
        </div>
      </aside>

      {menuOpen && <button className="mobile-scrim" onClick={() => setMenuOpen(false)} aria-label="Close menu" />}

      <main className="main-column">
        <header className="topbar">
          <div className="topbar__breadcrumbs"><button className="icon-button topbar__menu" onClick={() => setMenuOpen(true)} aria-label="Open navigation"><span className="hamburger"><i /><i /><i /></span></button><span className="breadcrumb-muted">OraPulse</span><span className="breadcrumb-separator">/</span><span className="breadcrumb-current">Overview</span></div>
          <div className="topbar__right"><span className="connection-summary"><span className="status-indicator status-indicator--muted" /> REGISTRY NOT CONFIGURED</span><button className="avatar-button" title="Authentication is not implemented yet" aria-label="User authentication is not yet available">OP</button></div>
        </header>

        <div className="page-container">
          <Routes>
            <Route path="/" element={<OverviewPage onRefresh={refresh} />} />
            <Route path="*" element={<div className="not-found"><h1>Page not found.</h1><Link to="/">Back to overview <ArrowUpRight size={15} /></Link></div>} />
          </Routes>
          <footer className="page-footer"><span>ORAPULSE · ORACLE OBSERVABILITY</span><span>Data is shown only after it has been collected and stored.</span></footer>
        </div>
      </main>
    </div>
  )
}

export default App
