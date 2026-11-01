import { Activity, Database, Pencil, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, api } from '../../api/client'
import type { AuthenticationMode, Target, TargetInput } from '../../api/client'
import { useAuth } from '../auth/useAuth'
import { ConfirmDialog } from '../../components/ConfirmDialog'

interface TargetDraft {
  display_name: string
  host: string
  port: string
  service_name: string
  username: string
  password: string
  authentication_mode: AuthenticationMode
  enabled: boolean
}

const emptyDraft: TargetDraft = {
  display_name: '',
  host: '',
  port: '1521',
  service_name: '',
  username: '',
  password: '',
  authentication_mode: 'password',
  enabled: true,
}

function toPayload(draft: TargetDraft, includePassword: boolean): TargetInput {
  const payload: TargetInput = {
    display_name: draft.display_name,
    host: draft.host,
    port: Number(draft.port),
    service_name: draft.service_name,
    username: draft.username,
    authentication_mode: draft.authentication_mode,
    enabled: draft.enabled,
  }
  if (includePassword) payload.password = draft.password
  return payload
}

function draftFromTarget(target: Target): TargetDraft {
  return {
    display_name: target.display_name,
    host: target.host,
    port: String(target.port),
    service_name: target.service_name,
    username: target.username,
    password: '',
    authentication_mode: target.authentication_mode,
    enabled: target.enabled,
  }
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError && [409, 422].includes(error.status)) return error.message
  if (error instanceof ApiError && error.status === 0) return error.message
  return 'The request could not be completed. Check the connection and try again.'
}

export function TargetsPage() {
  const { csrfToken, user } = useAuth()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState<Target | null>(null)
  const [creating, setCreating] = useState(false)
  const [draft, setDraft] = useState<TargetDraft>(emptyDraft)
  const [formError, setFormError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [testResults, setTestResults] = useState<Record<string, string>>({})
  const [pendingRemoval, setPendingRemoval] = useState<Target | null>(null)
  const targets = useQuery({
    queryKey: ['targets'],
    queryFn: api.listTargets,
    enabled: user?.role === 'admin',
    retry: false,
  })

  const sortedTargets = useMemo(
    () => [...(targets.data ?? [])].sort((left, right) => left.display_name.localeCompare(right.display_name)),
    [targets.data],
  )

  const save = useMutation({
    mutationFn: async () => {
      if (!csrfToken) throw new Error('Your session needs to be refreshed before saving.')
      const payload = toPayload(draft, creating || draft.password.length > 0)
      return editing
        ? api.updateTarget(editing.id, payload, csrfToken)
        : api.createTarget(payload, csrfToken)
    },
    onSuccess: async () => {
      setDraft(emptyDraft)
      setEditing(null)
      setCreating(false)
      setFormError(null)
      setNotice('Database connection saved.')
      await queryClient.invalidateQueries({ queryKey: ['targets'] })
    },
    onError: (error) => setFormError(errorMessage(error)),
  })

  const remove = useMutation({
    mutationFn: async (targetId: string) => {
      if (!csrfToken) throw new Error('Your session needs to be refreshed before deleting.')
      await api.deleteTarget(targetId, csrfToken)
    },
    onSuccess: async () => {
      setNotice('Database connection removed.')
      setPendingRemoval(null)
      await queryClient.invalidateQueries({ queryKey: ['targets'] })
    },
    onError: (error) => setFormError(errorMessage(error)),
  })

  const cancelRemoval = useCallback(() => setPendingRemoval(null), [])

  const connectionTest = useMutation({
    mutationFn: async (targetId: string) => {
      if (!csrfToken) throw new Error('Your session needs to be refreshed before testing.')
      return api.testTarget(targetId, csrfToken)
    },
    onSuccess: (result, targetId) => {
      const summary = result.success
        ? `Connected${result.database_name ? ` to ${result.database_name}` : ''}${result.latency_ms === null ? '' : ` in ${result.latency_ms} ms`}.`
        : `Connection failed (${result.error_category ?? 'unknown'}).`
      setTestResults((previous) => ({ ...previous, [targetId]: summary }))
    },
    onError: (error, targetId) => {
      setTestResults((previous) => ({ ...previous, [targetId]: errorMessage(error) }))
    },
  })

  function startCreate() {
    setEditing(null)
    setDraft(emptyDraft)
    setFormError(null)
    setNotice(null)
    setCreating(true)
  }

  function startEdit(target: Target) {
    setCreating(false)
    setEditing(target)
    setDraft(draftFromTarget(target))
    setFormError(null)
    setNotice(null)
  }

  function cancelEdit() {
    setCreating(false)
    setEditing(null)
    setDraft(emptyDraft)
    setFormError(null)
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)
    setNotice(null)
    save.mutate()
  }

  const formOpen = creating || editing !== null
  const isSys = draft.username.trim().toLowerCase() === 'sys'

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <p className="eyebrow page-kicker"><span className="live-dot" /> CONNECTION REGISTRY</p>
          <h1>Databases<span className="page-heading__period">.</span></h1>
          <p className="page-heading__description">Manage encrypted connection details and run a bounded, read-only identity check.</p>
        </div>
        <button className="primary-button" type="button" onClick={startCreate}><Plus size={16} />Add database</button>
      </header>

      {notice && <div className="form-notice" role="status">{notice}</div>}
      {formError && !formOpen && <div className="form-error" role="alert">{formError}</div>}

      {formOpen && (
        <section className="panel target-form-panel" aria-labelledby="target-form-title">
          <div className="panel__heading">
            <div><p className="eyebrow">ENCRYPTED CREDENTIALS</p><h2 id="target-form-title">{editing ? 'Edit database' : 'Add database'}</h2><p className="panel__subtitle">Passwords are submitted only to the API and are never saved in browser storage.</p></div>
          </div>
          {formError && <div className="form-error" role="alert">{formError}</div>}
          <form className="target-form" onSubmit={submit}>
            <label className="field"><span>Display name</span><input required maxLength={128} value={draft.display_name} onChange={(event) => setDraft({ ...draft, display_name: event.target.value })} /></label>
            <label className="field"><span>Host</span><input required maxLength={253} autoComplete="off" value={draft.host} onChange={(event) => setDraft({ ...draft, host: event.target.value })} /></label>
            <label className="field"><span>Port</span><input type="number" min={1} max={65535} required value={draft.port} onChange={(event) => setDraft({ ...draft, port: event.target.value })} /></label>
            <label className="field"><span>Service name</span><input required maxLength={128} value={draft.service_name} onChange={(event) => setDraft({ ...draft, service_name: event.target.value })} /></label>
            <label className="field"><span>Database username</span><input required maxLength={128} autoComplete="off" value={draft.username} onChange={(event) => setDraft({ ...draft, username: event.target.value })} /></label>
            <label className="field"><span>Password{editing ? ' (leave blank to keep existing)' : ''}</span><input type="password" autoComplete="new-password" maxLength={1024} required={!editing} value={draft.password} onChange={(event) => setDraft({ ...draft, password: event.target.value })} /></label>
            <label className="field"><span>Authentication mode</span><select value={draft.authentication_mode} onChange={(event) => setDraft({ ...draft, authentication_mode: event.target.value as AuthenticationMode })}><option value="password">Password</option><option value="sysdba">SYSDBA (development only)</option></select></label>
            <label className="field field--checkbox"><input type="checkbox" checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} /><span>Connection enabled</span></label>
            {(isSys || draft.authentication_mode === 'sysdba') && <p className="form-warning">SYSDBA is restricted to explicitly opted-in local development. Production must use a dedicated least-privilege monitoring user.</p>}
            <div className="target-form__actions">
              <button className="primary-button" type="submit" disabled={save.isPending}>{save.isPending ? 'Saving…' : editing ? 'Save changes' : 'Register database'}</button>
              <button className="secondary-button" type="button" onClick={cancelEdit} disabled={save.isPending}>Cancel</button>
            </div>
          </form>
        </section>
      )}

      <section className="panel" aria-labelledby="target-list-title">
        <div className="panel__heading panel__heading--row">
          <div><p className="eyebrow">CENTRAL REGISTRY</p><h2 id="target-list-title">Registered databases</h2><p className="panel__subtitle">Stored credentials are encrypted by the backend; only their presence is shown here.</p></div>
          <button className="icon-button" type="button" aria-label="Refresh databases" onClick={() => void queryClient.invalidateQueries({ queryKey: ['targets'] })}><RefreshCw size={15} /></button>
        </div>
        {targets.isLoading && <p className="target-state" role="status">Loading registered databases…</p>}
        {targets.isError && <div className="form-error" role="alert">{errorMessage(targets.error)}</div>}
        {!targets.isLoading && !targets.isError && sortedTargets.length === 0 && <div className="target-empty"><Database size={25} /><strong>No databases registered</strong><span>Add an authorized Oracle target to begin. This page does not collect metrics.</span></div>}
        {sortedTargets.length > 0 && (
          <div className="target-table-wrap">
            <table className="target-table">
              <thead><tr><th scope="col">Database</th><th scope="col">Endpoint</th><th scope="col">Account</th><th scope="col">Credential</th><th scope="col">State</th><th scope="col">Actions</th></tr></thead>
              <tbody>{sortedTargets.map((target) => (
                <tr key={target.id}>
                  <td><strong>{target.display_name}</strong><span>{target.service_name}</span></td>
                  <td>{target.host}:{target.port}</td>
                  <td>{target.username}<span>{target.authentication_mode === 'sysdba' ? 'SYSDBA' : 'Password'}</span></td>
                  <td>{target.has_credentials ? 'Stored securely' : 'Missing'}</td>
                  <td><span className={`target-state-pill ${target.enabled ? 'target-state-pill--on' : ''}`}>{target.enabled ? 'Enabled' : 'Disabled'}</span></td>
                  <td><div className="target-actions">
                    <button className="secondary-button secondary-button--small" type="button" disabled={connectionTest.isPending} onClick={() => connectionTest.mutate(target.id)}><Activity size={14} />Test</button>
                    <button className="icon-button" type="button" aria-label={`Edit ${target.display_name}`} onClick={() => startEdit(target)}><Pencil size={15} /></button>
                    <button className="icon-button icon-button--danger" type="button" aria-label={`Delete ${target.display_name}`} onClick={() => { setPendingRemoval(target); setFormError(null) }} disabled={remove.isPending}><Trash2 size={15} /></button>
                  </div>{testResults[target.id] && <span className="target-test-result" role="status">{testResults[target.id]}</span>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
      <p className="target-security-note">Connection tests execute only a fixed read-only identity query. No target configuration or data is changed.</p>
      <ConfirmDialog
        open={pendingRemoval !== null}
        title="Remove database connection?"
        confirmLabel="Remove database"
        busy={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : null}
        onCancel={cancelRemoval}
        onConfirm={() => { if (pendingRemoval) remove.mutate(pendingRemoval.id) }}
      >
        {pendingRemoval && <span>Remove <strong>{pendingRemoval.display_name}</strong> from the OraPulse registry? Stored encrypted credentials and future collection configuration will no longer be available for this target.</span>}
      </ConfirmDialog>
    </div>
  )
}
