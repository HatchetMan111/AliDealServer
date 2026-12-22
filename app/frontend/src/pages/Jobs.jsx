import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { categoryLabel, fmtDate, jobTypeLabel, num } from '../utils.js'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  IconAlert,
  IconClock,
  IconEdit,
  IconPlay,
  IconPlus,
  IconRefresh,
  IconSearch,
  IconTrash,
  LoadingBlock,
  Modal,
  Toggle,
  useToast,
} from '../components/ui.jsx'

const cronPresets = [
  { label: 'Alle 15 Min.', value: '*/15 * * * *' },
  { label: 'Stündlich', value: '0 * * * *' },
  { label: 'Alle 6 Std.', value: '0 */6 * * *' },
  { label: 'Täglich 03:30', value: '30 3 * * *' },
]

const emptyJob = {
  name: '',
  job_type: 'watchlist',
  cron: '0 * * * *',
  timezone: 'Europe/Berlin',
  enabled: false,
  search_rule_id: '',
  limit: '30',
}

const emptyRule = {
  name: '',
  keywords: '',
  category: '',
  cron: '0 */6 * * *',
  enabled: false,
  notify: true,
  min_score: '',
  max_landed: '',
  warehouse: '',
  page_size: '20',
  sort: '',
}

function filterSummary(filters) {
  if (!filters) return 'keine Filter'
  const parts = []
  if (filters.min_score) parts.push(`Score ≥ ${filters.min_score}`)
  if (filters.max_landed) parts.push(`max. ${filters.max_landed} €`)
  if (filters.warehouse) parts.push(`Lager ${filters.warehouse}`)
  if (filters.page_size) parts.push(`${filters.page_size} Treffer`)
  if (filters.sort) parts.push(`Sortierung ${filters.sort}`)
  return parts.join(' · ') || 'keine Filter'
}

function RunStats({ stats }) {
  if (!stats) return <span className="muted">–</span>
  const entries = Object.entries(stats).filter(([key]) => key !== 'duration_ms')
  return (
    <span className="run-stats">
      {stats.duration_ms !== undefined && <span>{stats.duration_ms} ms</span>}
      {entries.slice(0, 6).map(([key, value]) => (
        <span key={key}>
          {key}: {Array.isArray(value) ? `${value.length} Eintr.` : typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value)}
        </span>
      ))}
    </span>
  )
}

export default function Jobs({ categories, onOpenSettings }) {
  const toast = useToast()
  const [jobs, setJobs] = useState([])
  const [rules, setRules] = useState([])
  const [apiConfigured, setApiConfigured] = useState(true)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [jobModal, setJobModal] = useState(null)
  const [jobForm, setJobForm] = useState(emptyJob)
  const [savingJob, setSavingJob] = useState(false)
  const [ruleModal, setRuleModal] = useState(null)
  const [ruleForm, setRuleForm] = useState(emptyRule)
  const [savingRule, setSavingRule] = useState(false)
  const [expandedJob, setExpandedJob] = useState(null)
  const [runs, setRuns] = useState([])
  const [runsJob, setRunsJob] = useState(null)
  const [runningId, setRunningId] = useState(null)

  const loadJobs = useCallback(async () => {
    try {
      const data = await api('/api/jobs')
      setJobs(data.items || [])
    } catch (err) {
      setError(err.message)
    }
  }, [])

  const loadRuns = useCallback(async (jobId) => {
    if (!jobId) return
    try {
      const data = await api(`/api/jobs/${jobId}/runs?limit=15`)
      setRuns(data.items || [])
    } catch (err) {
      setError(err.message)
    }
  }, [])

  const loadAll = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [jobData, ruleData, settingsData] = await Promise.all([
        api('/api/jobs'),
        api('/api/search-rules'),
        api('/api/settings'),
      ])
      setJobs(jobData.items || [])
      setRules(ruleData.items || [])
      setApiConfigured(Boolean(settingsData.api?.configured))
      if (expandedJob) await loadRuns(expandedJob)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [expandedJob, loadRuns])

  useEffect(() => {
    loadAll()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!expandedJob) return undefined
    setRunsJob(jobs.find((job) => job.id === expandedJob) || null)
    loadRuns(expandedJob)
    const timer = window.setInterval(async () => {
      await loadRuns(expandedJob)
      try {
        const data = await api('/api/jobs')
        setJobs(data.items || [])
      } catch {
        /* stiller Poll-Fehler */
      }
    }, 2000)
    return () => window.clearInterval(timer)
  }, [expandedJob, loadRuns])

  function openJobModal(job = null) {
    if (job) {
      setJobForm({
        name: job.name,
        job_type: job.job_type,
        cron: job.cron,
        timezone: job.timezone || 'Europe/Berlin',
        enabled: Boolean(job.enabled),
        search_rule_id: job.payload?.search_rule_id ? String(job.payload.search_rule_id) : '',
        limit: job.payload?.limit ? String(job.payload.limit) : '30',
      })
      setJobModal({ mode: 'edit', id: job.id })
    } else {
      setJobForm({ ...emptyJob, search_rule_id: rules[0] ? String(rules[0].id) : '' })
      setJobModal({ mode: 'create' })
    }
  }

  async function submitJob(event) {
    event.preventDefault()
    setSavingJob(true)
    try {
      const payload = {}
      if (jobForm.job_type === 'deal_scan') {
        if (!jobForm.search_rule_id) throw new Error('Bitte eine Suchregel auswählen oder zuerst unten anlegen.')
        payload.search_rule_id = Number(jobForm.search_rule_id)
      } else if (jobForm.job_type === 'capture_refresh') {
        payload.limit = Math.max(1, Math.round(num(jobForm.limit) ?? 30))
      }
      const body = {
        name: jobForm.name.trim(),
        job_type: jobForm.job_type,
        cron: jobForm.cron.trim(),
        timezone: jobForm.timezone.trim(),
        enabled: jobForm.enabled,
        payload,
      }
      if (jobModal.mode === 'edit') {
        await api(`/api/jobs/${jobModal.id}`, { method: 'PATCH', body })
        toast.push('Job aktualisiert', 'ok')
      } else {
        await api('/api/jobs', { method: 'POST', body })
        toast.push('Job angelegt', 'ok')
      }
      setJobModal(null)
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingJob(false)
    }
  }

  async function toggleJob(job, enabled) {
    try {
      await api(`/api/jobs/${job.id}`, { method: 'PATCH', body: { enabled } })
      await loadJobs()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function deleteJob(job) {
    if (!window.confirm(`Job „${job.name}“ löschen?`)) return
    try {
      await api(`/api/jobs/${job.id}`, { method: 'DELETE' })
      if (expandedJob === job.id) setExpandedJob(null)
      toast.push('Job gelöscht', 'ok')
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function runNow(job) {
    setRunningId(job.id)
    try {
      await api(`/api/jobs/${job.id}/run`, { method: 'POST' })
      toast.push('Job gestartet', 'ok')
      setExpandedJob(job.id)
      await loadRuns(job.id)
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setRunningId(null)
    }
  }

  function openRuleModal(rule = null) {
    if (rule) {
      const filters = rule.filters || {}
      setRuleForm({
        name: rule.name,
        keywords: rule.keywords,
        category: rule.category || '',
        cron: rule.cron,
        enabled: Boolean(rule.enabled),
        notify: Boolean(rule.notify),
        min_score: filters.min_score !== undefined ? String(filters.min_score) : '',
        max_landed: filters.max_landed !== undefined ? String(filters.max_landed) : '',
        warehouse: filters.warehouse || '',
        page_size: filters.page_size !== undefined ? String(filters.page_size) : '20',
        sort: filters.sort || '',
      })
      setRuleModal({ mode: 'edit', id: rule.id })
    } else {
      setRuleForm({ ...emptyRule })
      setRuleModal({ mode: 'create' })
    }
  }

  async function submitRule(event) {
    event.preventDefault()
    setSavingRule(true)
    try {
      const filters = {}
      if (ruleForm.min_score !== '' && num(ruleForm.min_score) !== null) filters.min_score = num(ruleForm.min_score)
      if (ruleForm.max_landed !== '' && num(ruleForm.max_landed) !== null) filters.max_landed = num(ruleForm.max_landed)
      if (ruleForm.warehouse) filters.warehouse = ruleForm.warehouse
      if (ruleForm.page_size !== '' && num(ruleForm.page_size) !== null) filters.page_size = Math.max(1, Math.min(50, Math.round(num(ruleForm.page_size))))
      if (ruleForm.sort) filters.sort = ruleForm.sort
      const body = {
        name: ruleForm.name.trim(),
        keywords: ruleForm.keywords.trim(),
        category: ruleForm.category || null,
        cron: ruleForm.cron.trim(),
        enabled: ruleForm.enabled,
        notify: ruleForm.notify,
        filters,
      }
      if (ruleModal.mode === 'edit') {
        await api(`/api/search-rules/${ruleModal.id}`, { method: 'PATCH', body })
        toast.push('Suchregel aktualisiert', 'ok')
      } else {
        await api('/api/search-rules', { method: 'POST', body })
        toast.push('Suchregel angelegt', 'ok')
      }
      setRuleModal(null)
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingRule(false)
    }
  }

  async function toggleRule(rule, enabled) {
    try {
      await api(`/api/search-rules/${rule.id}`, { method: 'PATCH', body: { enabled } })
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function deleteRule(rule) {
    if (!window.confirm(`Suchregel „${rule.name}“ und ihren Cron-Job löschen?`)) return
    try {
      await api(`/api/search-rules/${rule.id}`, { method: 'DELETE' })
      toast.push('Suchregel gelöscht', 'ok')
      if (rule.job_id === expandedJob) setExpandedJob(null)
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  const rulesById = useMemo(() => Object.fromEntries(rules.map((rule) => [rule.id, rule])), [rules])

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Cron-Jobs & Suchen</h1>
          <p className="muted">Automatische Preisprüfungen, Deal-Scans und Wartung – persistent und nachvollziehbar.</p>
        </div>
        <div className="button-row">
          <button type="button" className="btn btn-secondary" onClick={loadAll}>
            <IconRefresh size={16} /> Aktualisieren
          </button>
          <button type="button" className="btn btn-primary" onClick={() => openJobModal()}>
            <IconPlus size={16} /> Neuer Job
          </button>
        </div>
      </div>

      <ErrorBanner message={error} onRetry={loadAll} />
      {!apiConfigured && (
        <div className="info-banner">
          <IconAlert size={16} />
          <span>
            AliExpress-API ist nicht konfiguriert. Deal-Scans und API-Refreshes schlagen fehl; Watchlist-Prüfungen nutzen nur lokale Daten.
          </span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onOpenSettings}>API einrichten</button>
        </div>
      )}

      {loading && jobs.length === 0 ? (
        <LoadingBlock />
      ) : (
        <>
          <section className="jobs-section">
            <h2>Jobs</h2>
            {jobs.length === 0 ? (
              <EmptyState icon={<IconClock size={32} />} title="Keine Jobs">
                Lege einen Job an, z. B. stündliche Watchlist-Prüfung oder tägliche Wartung.
              </EmptyState>
            ) : (
              <div className="job-list">
                {jobs.map((job) => {
                  const expanded = expandedJob === job.id
                  const rule = job.payload?.search_rule_id ? rulesById[job.payload.search_rule_id] : null
                  return (
                    <article className={`job-card ${expanded ? 'is-expanded' : ''}`} key={job.id}>
                      <div className="job-main">
                        <div className="job-title-row">
                          <strong>{job.name}</strong>
                          <Badge tone="muted">{jobTypeLabel(job.job_type)}</Badge>
                          {!job.enabled && <Badge tone="warn">deaktiviert</Badge>}
                          {job.last_status === 'error' && <Badge tone="bad">letzter Lauf fehlgeschlagen</Badge>}
                        </div>
                        <div className="job-meta">
                          <code>{job.cron}</code>
                          <span className="muted small">{job.timezone}</span>
                          {rule && <span className="muted small">Regel: {rule.name} · „{rule.keywords}“</span>}
                          {job.job_type === 'capture_refresh' && job.payload?.limit && (
                            <span className="muted small">Limit {job.payload.limit}</span>
                          )}
                        </div>
                        <div className="job-times muted small">
                          Nächste Läufe: {job.enabled && job.next_runs?.length
                            ? job.next_runs.map((run) => fmtDate(run)).join(' · ')
                            : '– (deaktiviert)'}
                          {job.last_run_at ? ` · zuletzt ${fmtDate(job.last_run_at)}` : ''}
                        </div>
                        {job.last_error && <div className="job-error">{job.last_error}</div>}
                      </div>
                      <div className="job-actions">
                        <Toggle checked={job.enabled} onChange={(value) => toggleJob(job, value)} label="Job aktiv" />
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => runNow(job)}
                          disabled={runningId === job.id || Boolean(job.locked_at)}
                        >
                          <IconPlay size={14} /> {runningId === job.id ? 'Startet …' : 'Jetzt ausführen'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setExpandedJob(expanded ? null : job.id)}
                        >
                          {expanded ? 'Verlauf ausblenden' : 'Verlauf'}
                        </button>
                        <button type="button" className="icon-btn" onClick={() => openJobModal(job)} title="Bearbeiten" aria-label="Bearbeiten">
                          <IconEdit size={16} />
                        </button>
                        <button type="button" className="icon-btn danger" onClick={() => deleteJob(job)} title="Löschen" aria-label="Löschen">
                          <IconTrash size={16} />
                        </button>
                      </div>
                      {expanded && (
                        <div className="job-runs">
                          <h4>Lauf-Historie {runsJob && runsJob.id === job.id ? '' : ''}</h4>
                          {runs.length === 0 ? (
                            <p className="muted small">Noch keine Läufe aufgezeichnet.</p>
                          ) : (
                            <div className="table-wrap">
                              <table className="data-table compact">
                                <thead>
                                  <tr>
                                    <th>#</th>
                                    <th>Start</th>
                                    <th>Auslöser</th>
                                    <th>Status</th>
                                    <th>Ergebnis / Fehler</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {runs.map((run) => (
                                    <tr key={run.id}>
                                      <td>{run.id}</td>
                                      <td>{fmtDate(run.started_at)}</td>
                                      <td>{run.trigger}</td>
                                      <td>
                                        <Badge tone={run.status === 'ok' ? 'good' : run.status === 'running' ? 'warn' : 'bad'}>
                                          {run.status}
                                        </Badge>
                                      </td>
                                      <td>
                                        {run.error ? <span className="error-text">{run.error}</span> : <RunStats stats={run.stats} />}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>
                      )}
                    </article>
                  )
                })}
              </div>
            )}
          </section>

          <section className="jobs-section">
            <div className="section-heading">
              <div>
                <h2>Gespeicherte Deal-Suchen</h2>
                <p className="muted small">Jede Suchregel ist mit einem Deal-Scan-Job verbunden.</p>
              </div>
              <button type="button" className="btn btn-secondary" onClick={() => openRuleModal()}>
                <IconPlus size={16} /> Neue Suchregel
              </button>
            </div>
            {rules.length === 0 ? (
              <EmptyState icon={<IconSearch size={32} />} title="Keine Suchregeln">
                Lege Suchbegriffe und Filter an. Neue Treffer erscheinen im Dealradar und können Alarme auslösen.
              </EmptyState>
            ) : (
              <div className="rule-list">
                {rules.map((rule) => {
                  const job = rule.job
                  return (
                    <article className="rule-card" key={rule.id}>
                      <div className="rule-main">
                        <div className="job-title-row">
                          <strong>{rule.name}</strong>
                          <Badge tone={rule.enabled ? 'good' : 'warn'}>{rule.enabled ? 'aktiv' : 'deaktiviert'}</Badge>
                          {rule.category && <Badge tone="muted">{categoryLabel(categories, rule.category)}</Badge>}
                        </div>
                        <div className="rule-keywords">„{rule.keywords}“</div>
                        <div className="muted small">
                          Filter: {filterSummary(rule.filters)} · Cron <code>{rule.cron}</code>
                          {job?.next_run_at && rule.enabled ? ` · nächster Lauf ${fmtDate(job.next_run_at)}` : ''}
                        </div>
                        {rule.last_run_at && <div className="muted small">zuletzt gelaufen: {fmtDate(rule.last_run_at)}</div>}
                      </div>
                      <div className="job-actions">
                        <Toggle checked={rule.enabled} onChange={(value) => toggleRule(rule, value)} label="Suchregel aktiv" />
                        <button type="button" className="icon-btn" onClick={() => openRuleModal(rule)} title="Bearbeiten" aria-label="Bearbeiten">
                          <IconEdit size={16} />
                        </button>
                        <button type="button" className="icon-btn danger" onClick={() => deleteRule(rule)} title="Löschen" aria-label="Löschen">
                          <IconTrash size={16} />
                        </button>
                      </div>
                    </article>
                  )
                })}
              </div>
            )}
          </section>
        </>
      )}

      <Modal
        open={jobModal !== null}
        onClose={() => setJobModal(null)}
        title={jobModal?.mode === 'edit' ? 'Job bearbeiten' : 'Neuer Cron-Job'}
      >
        <form className="form-stack" onSubmit={submitJob}>
          <label>
            Name
            <input type="text" required value={jobForm.name} onChange={(e) => setJobForm({ ...jobForm, name: e.target.value })} />
          </label>
          <div className="form-grid two">
            <label>
              Typ
              <select value={jobForm.job_type} onChange={(e) => setJobForm({ ...jobForm, job_type: e.target.value })}>
                <option value="watchlist">Watchlist prüfen</option>
                <option value="deal_scan">Deal-Suche ausführen</option>
                <option value="capture_refresh">Capture-Preise aktualisieren</option>
                <option value="maintenance">Wartung (Ablauf & Historie)</option>
              </select>
            </label>
            <label>
              Zeitzone
              <input type="text" value={jobForm.timezone} onChange={(e) => setJobForm({ ...jobForm, timezone: e.target.value })} />
            </label>
          </div>
          <label>
            Cron-Ausdruck (5 Felder: Minute Stunde Tag Monat Wochentag)
            <input type="text" required value={jobForm.cron} onChange={(e) => setJobForm({ ...jobForm, cron: e.target.value })} placeholder="0 */6 * * *" />
          </label>
          <div className="preset-row">
            {cronPresets.map((preset) => (
              <button key={preset.value} type="button" className="chip-btn" onClick={() => setJobForm({ ...jobForm, cron: preset.value })}>
                {preset.label}
              </button>
            ))}
          </div>
          {jobForm.job_type === 'deal_scan' && (
            <label>
              Suchregel
              <select value={jobForm.search_rule_id} onChange={(e) => setJobForm({ ...jobForm, search_rule_id: e.target.value })}>
                <option value="">– auswählen –</option>
                {rules.map((rule) => (
                  <option key={rule.id} value={rule.id}>{rule.name} („{rule.keywords}“)</option>
                ))}
              </select>
              {rules.length === 0 && <small>Lege zuerst unten eine Suchregel an.</small>}
            </label>
          )}
          {jobForm.job_type === 'capture_refresh' && (
            <label>
              Max. Produkte pro Lauf
              <input type="number" min="1" max="100" value={jobForm.limit} onChange={(e) => setJobForm({ ...jobForm, limit: e.target.value })} />
            </label>
          )}
          <label className="checkbox-row">
            <input type="checkbox" checked={jobForm.enabled} onChange={(e) => setJobForm({ ...jobForm, enabled: e.target.checked })} />
            Job aktiv (läuft nach Cron-Zeitplan)
          </label>
          <div className="button-row right">
            <button type="button" className="btn btn-ghost" onClick={() => setJobModal(null)}>Abbrechen</button>
            <button type="submit" className="btn btn-primary" disabled={savingJob}>
              {savingJob ? 'Speichert …' : 'Job speichern'}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={ruleModal !== null}
        onClose={() => setRuleModal(null)}
        title={ruleModal?.mode === 'edit' ? 'Suchregel bearbeiten' : 'Neue Deal-Suche'}
      >
        <form className="form-stack" onSubmit={submitRule}>
          <label>
            Name
            <input type="text" required value={ruleForm.name} onChange={(e) => setRuleForm({ ...ruleForm, name: e.target.value })} />
          </label>
          <label>
            Suchbegriffe
            <input type="text" required value={ruleForm.keywords} onChange={(e) => setRuleForm({ ...ruleForm, keywords: e.target.value })} placeholder="z. B. usb c kabel 100w" />
          </label>
          <div className="form-grid two">
            <label>
              Warenart (optional)
              <select value={ruleForm.category} onChange={(e) => setRuleForm({ ...ruleForm, category: e.target.value })}>
                <option value="">Alle</option>
                {(categories || []).map((cat) => (
                  <option key={cat.code} value={cat.code}>{cat.label}</option>
                ))}
              </select>
            </label>
            <label>
              Cron (für automatischen Lauf)
              <input type="text" required value={ruleForm.cron} onChange={(e) => setRuleForm({ ...ruleForm, cron: e.target.value })} />
            </label>
          </div>
          <div className="preset-row">
            {cronPresets.map((preset) => (
              <button key={preset.value} type="button" className="chip-btn" onClick={() => setRuleForm({ ...ruleForm, cron: preset.value })}>
                {preset.label}
              </button>
            ))}
          </div>
          <div className="form-grid two">
            <label>
              Mindest-Deal-Score
              <input type="number" min="0" max="100" value={ruleForm.min_score} onChange={(e) => setRuleForm({ ...ruleForm, min_score: e.target.value })} placeholder="z. B. 45" />
            </label>
            <label>
              Max. Landed Cost (€)
              <input type="number" min="0" step="0.01" value={ruleForm.max_landed} onChange={(e) => setRuleForm({ ...ruleForm, max_landed: e.target.value })} />
            </label>
            <label>
              Lager
              <select value={ruleForm.warehouse} onChange={(e) => setRuleForm({ ...ruleForm, warehouse: e.target.value })}>
                <option value="">Egal</option>
                <option value="CN">China-Lager</option>
                <option value="EU">EU-Lager</option>
              </select>
            </label>
            <label>
              Treffer pro Lauf
              <input type="number" min="1" max="50" value={ruleForm.page_size} onChange={(e) => setRuleForm({ ...ruleForm, page_size: e.target.value })} />
            </label>
          </div>
          <label className="checkbox-row">
            <input type="checkbox" checked={ruleForm.enabled} onChange={(e) => setRuleForm({ ...ruleForm, enabled: e.target.checked })} />
            Suchregel aktiv (Cron-Job läuft)
          </label>
          <label className="checkbox-row">
            <input type="checkbox" checked={ruleForm.notify} onChange={(e) => setRuleForm({ ...ruleForm, notify: e.target.checked })} />
            Alarm bei Treffern auslösen
          </label>
          <p className="muted small">
            Die Suche läuft über die offizielle AliExpress-API. Ohne API-Zugang bleibt der Job fehlerhaft – Capture und manuelle Erfassung funktionieren weiter.
          </p>
          <div className="button-row right">
            <button type="button" className="btn btn-ghost" onClick={() => setRuleModal(null)}>Abbrechen</button>
            <button type="submit" className="btn btn-primary" disabled={savingRule}>
              {savingRule ? 'Speichert …' : 'Suchregel speichern'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
