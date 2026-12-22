import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { categoryLabel, fmtDate, money, warehouseLabel } from '../utils.js'
import { ProductDetailModal, AlternativesModal } from '../components/products.jsx'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  IconAlert,
  IconBell,
  IconCheck,
  IconEye,
  IconRefresh,
  LoadingBlock,
  Modal,
  ScoreBadge,
  Sparkline,
  Toggle,
  useToast,
} from '../components/ui.jsx'

export default function Watchlist({ categories, onChanged }) {
  const toast = useToast()
  const [items, setItems] = useState([])
  const [alerts, setAlerts] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [detailId, setDetailId] = useState(null)
  const [alternativesId, setAlternativesId] = useState(null)
  const [editing, setEditing] = useState(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [watchData, alertData] = await Promise.all([
        api('/api/watchlist'),
        api('/api/alerts?limit=40'),
      ])
      setItems(watchData.items || [])
      setAlerts(alertData.items || [])
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function patchWatch(productId, body, successMessage = 'Watchlist aktualisiert') {
    try {
      await api(`/api/watchlist/${productId}`, { method: 'PATCH', body })
      toast.push(successMessage, 'ok')
      await load()
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function removeWatch(productId) {
    if (!window.confirm('Watchlist-Eintrag entfernen? Das Produkt selbst bleibt erhalten.')) return
    try {
      await api(`/api/watchlist/${productId}`, { method: 'DELETE' })
      toast.push('Entfernt', 'ok')
      await load()
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function saveEdit(event) {
    event.preventDefault()
    if (!editing) return
    setSaving(true)
    try {
      await api(`/api/watchlist/${editing.product_id}`, {
        method: 'PATCH',
        body: {
          target_landed_cost: editing.target === '' ? null : Number(editing.target),
          notify_drop_pct: Number(editing.drop || 0),
          all_time_low: editing.all_time_low,
          note: editing.note || null,
        },
      })
      toast.push('Alarm aktualisiert', 'ok')
      setEditing(null)
      await load()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  async function markRead(id) {
    try {
      await api(`/api/alerts/${id}/read`, { method: 'POST' })
      setAlerts((current) => current.map((alert) => (alert.id === id ? { ...alert, read: 1 } : alert)))
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function markAllRead() {
    try {
      await api('/api/alerts/read-all', { method: 'POST' })
      setAlerts((current) => current.map((alert) => ({ ...alert, read: 1 })))
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Watchlist & Alarme</h1>
          <p className="muted">Zielpreise, Preisstürze und neue Tiefstpreise im Blick behalten.</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={load}>
          <IconRefresh size={16} /> Aktualisieren
        </button>
      </div>

      <ErrorBanner message={error} onRetry={load} />
      <div className="two-column">
        <section>
          {loading && items.length === 0 ? (
            <LoadingBlock />
          ) : items.length === 0 ? (
            <EmptyState icon={<IconEye size={34} />} title="Watchlist ist leer">
              Öffne ein Produkt im Dealradar und aktiviere „Zur Watchlist“, um Preisalarme zu erhalten.
            </EmptyState>
          ) : (
            <div className="watch-list">
              {items.map((entry) => {
                const { product, offer, calculation, score, history, watch } = entry
                const landed = calculation.totals.landed_cost
                const target = watch.target_landed_cost
                return (
                  <article className={`watch-card ${watch.enabled ? '' : 'is-paused'}`} key={product.id}>
                    <div className="watch-main">
                      <div className="badge-row">
                        <Badge tone={offer?.warehouse === 'EU' ? 'good' : 'muted'}>{warehouseLabel(offer?.warehouse)}</Badge>
                        <Badge tone="muted">{categoryLabel(categories, product.category)}</Badge>
                        {!watch.enabled && <Badge tone="warn">pausiert</Badge>}
                        {score && <ScoreBadge score={score} />}
                      </div>
                      <button type="button" className="watch-title" onClick={() => setDetailId(product.id)}>
                        {product.title}
                      </button>
                      <div className="muted small">
                        {offer?.seller || 'Händler unbekannt'} · zuletzt {fmtDate(offer?.observed_at)}
                      </div>
                      <div className="watch-prices">
                        <div>
                          <span className="muted small">Landed Cost</span>
                          <strong>{money(landed)}</strong>
                        </div>
                        <div>
                          <span className="muted small">Zielpreis</span>
                          <strong>{target !== null && target !== undefined ? money(target) : '–'}</strong>
                        </div>
                        <div>
                          <span className="muted small">Preissturz-Alarm</span>
                          <strong>ab {Number(watch.notify_drop_pct).toFixed(0)} %</strong>
                        </div>
                        <Sparkline history={history} />
                      </div>
                      {target !== null && target !== undefined && landed <= target && (
                        <div className="target-hit"><IconCheck size={15} /> Zielpreis erreicht</div>
                      )}
                    </div>
                    <div className="watch-side">
                      <Toggle
                        checked={Boolean(watch.enabled)}
                        label="Watchlist-Eintrag aktiv"
                        onChange={(value) => patchWatch(product.id, { enabled: value }, value ? 'Aktiviert' : 'Pausiert')}
                      />
                      <div className="button-row">
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() =>
                            setEditing({
                              product_id: product.id,
                              title: product.title,
                              target: watch.target_landed_cost ?? '',
                              drop: watch.notify_drop_pct ?? 5,
                              all_time_low: Boolean(watch.all_time_low),
                              note: watch.note || '',
                            })
                          }
                        >
                          Alarm bearbeiten
                        </button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAlternativesId(product.id)}>
                          <IconEye size={15} /> Günstiger
                        </button>
                        <button type="button" className="btn btn-danger-ghost btn-sm" onClick={() => removeWatch(product.id)}>
                          Entfernen
                        </button>
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </section>

        <aside className="alerts-panel">
          <div className="section-heading">
            <h3><IconBell size={18} /> Alarme</h3>
            {alerts.some((alert) => !alert.read) && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={markAllRead}>
                Alle gelesen
              </button>
            )}
          </div>
          {alerts.length === 0 ? (
            <p className="muted small">Noch keine Alarme ausgelöst.</p>
          ) : (
            <div className="alert-list">
              {alerts.map((alert) => (
                <div key={alert.id} className={`alert-item ${alert.read ? 'is-read' : ''}`}>
                  <div className="alert-head">
                    <Badge tone={alert.alert_type === 'watch' ? 'warn' : 'good'}>{alert.alert_type}</Badge>
                    <span className="muted small">{fmtDate(alert.created_at)}</span>
                  </div>
                  <strong>{alert.title}</strong>
                  <p className="alert-body">{alert.body}</p>
                  {!alert.read && (
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => markRead(alert.id)}>
                      Als gelesen markieren
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>

      <Modal open={editing !== null} onClose={() => setEditing(null)} title="Preisalarm bearbeiten">
        {editing && (
          <form className="form-stack" onSubmit={saveEdit}>
            <p className="muted small">{editing.title}</p>
            <div className="form-grid two">
              <label>
                Zielpreis (Landed Cost, €)
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder="leer = kein Zielpreis"
                  value={editing.target}
                  onChange={(e) => setEditing({ ...editing, target: e.target.value })}
                />
              </label>
              <label>
                Preissturz-Alarm ab (%)
                <input
                  type="number"
                  min="0"
                  step="0.5"
                  value={editing.drop}
                  onChange={(e) => setEditing({ ...editing, drop: e.target.value })}
                />
              </label>
            </div>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={editing.all_time_low}
                onChange={(e) => setEditing({ ...editing, all_time_low: e.target.checked })}
              />
              Bei neuem Tiefstpreis alarmieren
            </label>
            <label>
              Notiz
              <input
                type="text"
                value={editing.note}
                onChange={(e) => setEditing({ ...editing, note: e.target.value })}
              />
            </label>
            <div className="button-row right">
              <button type="button" className="btn btn-ghost" onClick={() => setEditing(null)}>Abbrechen</button>
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? 'Speichert …' : 'Speichern'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ProductDetailModal
        productId={detailId}
        open={detailId !== null}
        onClose={() => setDetailId(null)}
        categories={categories}
        onChanged={load}
        onShowAlternatives={(id) => setAlternativesId(id)}
      />
      <AlternativesModal
        productId={alternativesId}
        open={alternativesId !== null}
        onClose={() => setAlternativesId(null)}
        categories={categories}
      />
    </div>
  )
}
