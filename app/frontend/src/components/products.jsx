import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import {
  categoryLabel,
  fmtDate,
  money,
  num,
  regimeText,
  safeUrl,
  warehouseLabel,
} from '../utils.js'
import {
  Badge,
  ErrorBanner,
  HistoryChart,
  IconAlert,
  IconArrow,
  IconCart,
  IconCheck,
  IconExternal,
  IconEye,
  IconLayers,
  IconTrash,
  LoadingBlock,
  Modal,
  ScoreBadge,
  useToast,
} from './ui.jsx'

export async function addProductToBasket(productId, { quantity = 1, offerId = null } = {}) {
  const baskets = await api('/api/baskets')
  let basket = baskets.items[0]
  if (!basket) {
    const created = await api('/api/baskets', { method: 'POST', body: { name: 'Mein Warenkorb' } })
    basket = created.basket
  }
  const body = { product_id: productId, quantity }
  if (offerId) body.offer_id = offerId
  return api(`/api/baskets/${basket.id}/items`, { method: 'POST', body })
}

export function CostBreakdown({ calc }) {
  if (!calc) return null
  const t = calc.totals
  return (
    <div className="cost-grid">
      <div className="cost-cell">
        <span>Warenwert</span>
        <strong>{money(t.goods)}</strong>
        {t.discounts > 0 && <small>− {money(t.discounts)} Coins/Coupon</small>}
      </div>
      <div className="cost-cell">
        <span>Versand</span>
        <strong>{money(t.shipping)}</strong>
      </div>
      <div className="cost-cell">
        <span>Zoll</span>
        <strong>{money(t.duty)}</strong>
      </div>
      <div className="cost-cell">
        <span>Bearbeitung</span>
        <strong>{money(t.handling)}</strong>
      </div>
      <div className="cost-cell">
        <span>MwSt. offen</span>
        <strong>{money(t.vat_due)}</strong>
        {t.vat_included > 0 && <small>{money(t.vat_included)} im Preis enthalten</small>}
      </div>
      <div className="cost-cell cost-total">
        <span>Landed Cost</span>
        <strong>{money(t.landed_cost)}</strong>
      </div>
    </div>
  )
}

export function ProductDetailModal({
  productId,
  open,
  onClose,
  categories,
  onChanged,
  onShowAlternatives,
}) {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [watch, setWatch] = useState({ target: '', drop: '5', allTimeLow: true, enabled: true, note: '' })
  const [savingWatch, setSavingWatch] = useState(false)
  const [busy, setBusy] = useState(false)

  async function load() {
    if (!productId) return
    setLoading(true)
    setError('')
    try {
      const result = await api(`/api/products/${productId}`)
      setData(result)
      const existing = result.watch
      setWatch({
        target: existing?.target_landed_cost ?? '',
        drop: existing?.notify_drop_pct ?? 5,
        allTimeLow: existing ? Boolean(existing.all_time_low) : true,
        enabled: existing ? Boolean(existing.enabled) : true,
        note: existing?.note || '',
      })
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open) load()
    else setData(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, productId])

  async function saveWatch() {
    if (!data) return
    setSavingWatch(true)
    try {
      const body = {
        product_id: data.product.id,
        target_landed_cost: watch.target === '' ? null : num(watch.target),
        notify_drop_pct: num(watch.drop) ?? 0,
        all_time_low: watch.allTimeLow,
        note: watch.note || null,
      }
      if (data.watch) {
        await api(`/api/watchlist/${data.product.id}`, {
          method: 'PATCH',
          body: { ...body, enabled: watch.enabled },
        })
      } else {
        await api('/api/watchlist', { method: 'POST', body })
      }
      toast.push('Watchlist gespeichert', 'ok')
      await load()
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingWatch(false)
    }
  }

  async function removeWatch() {
    if (!data || !window.confirm('Produkt von der Watchlist entfernen?')) return
    try {
      await api(`/api/watchlist/${data.product.id}`, { method: 'DELETE' })
      toast.push('Von der Watchlist entfernt', 'ok')
      await load()
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function handleAddToBasket(offerId = null) {
    if (!data) return
    setBusy(true)
    try {
      await addProductToBasket(data.product.id, { offerId })
      toast.push('In den Warenkorb gelegt', 'ok')
      onChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const product = data?.product
  const calc = data?.calculation
  const offer = data?.offer
  const link = safeUrl(product?.url)
  const watched = Boolean(data?.watch)

  return (
    <Modal open={open} onClose={onClose} title={product ? product.title : 'Produktdetails'} wide>
      {loading && !data && <LoadingBlock />}
      {error && <ErrorBanner message={error} onRetry={load} />}
      {data && product && (
        <div className="product-detail">
          <div className="detail-top">
            <div className="detail-image">
              {product.image_url ? <img src={product.image_url} alt="" loading="lazy" /> : <IconLayers size={42} />}
            </div>
            <div className="detail-summary">
              <div className="badge-row">
                <Badge tone={offer?.warehouse === 'EU' ? 'good' : 'muted'}>{warehouseLabel(offer?.warehouse)}</Badge>
                <Badge tone="muted">{categoryLabel(categories, product.category)}</Badge>
                {offer?.vat_included ? <Badge tone="good">MwSt. enthalten</Badge> : <Badge tone="warn">MwSt. offen</Badge>}
                {data.score && <ScoreBadge score={data.score} />}
              </div>
              <h3>{product.title}</h3>
              <p className="muted small">
                {offer?.seller || 'Unbekannter Händler'} · Item {product.item_id} · zuletzt {fmtDate(offer?.observed_at)}
              </p>
              <div className="detail-price-row">
                <div>
                  <span className="muted small">Landed Cost</span>
                  <div className="big-price">{money(calc.totals.landed_cost)}</div>
                </div>
                <div className="detail-actions">
                  {link && (
                    <a className="btn btn-secondary" href={link} target="_blank" rel="noreferrer noopener">
                      <IconExternal size={16} /> AliExpress
                    </a>
                  )}
                  <button type="button" className="btn btn-primary" onClick={() => handleAddToBasket(offer?.id)} disabled={busy}>
                    <IconCart size={16} /> In Warenkorb
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => onShowAlternatives?.(product.id)}
                  >
                    <IconEye size={16} /> Günstiger finden
                  </button>
                </div>
              </div>
              {data.score?.reasons?.length > 0 && (
                <div className="reason-row">
                  {data.score.reasons.map((reason) => (
                    <span key={reason} className="chip">
                      {reason}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="detail-section">
            <div className="section-heading">
              <h4>Kostenaufstellung</h4>
              <span className="muted small">{regimeText(calc)}</span>
            </div>
            <CostBreakdown calc={calc} />
            {calc.warnings.length > 0 && (
              <ul className="warning-list">
                {calc.warnings.map((warning) => (
                  <li key={warning}>
                    <IconAlert size={14} /> {warning}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="detail-grid">
            <div className="detail-section">
              <div className="section-heading">
                <h4>Preisverlauf (Landed Cost)</h4>
                <span className="muted small">{data.history?.length || 0} Messpunkte</span>
              </div>
              <HistoryChart history={data.history} />
            </div>
            <div className="detail-section watch-panel">
              <div className="section-heading">
                <h4>Beobachten & Alarm</h4>
                {watched && <Badge tone="good">aktiv</Badge>}
              </div>
              <div className="form-grid two">
                <label>
                  Zielpreis (Landed Cost, €)
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    placeholder={money(calc.totals.landed_cost)}
                    value={watch.target}
                    onChange={(e) => setWatch({ ...watch, target: e.target.value })}
                  />
                </label>
                <label>
                  Alarm bei Preissturz (%)
                  <input
                    type="number"
                    min="0"
                    step="0.5"
                    value={watch.drop}
                    onChange={(e) => setWatch({ ...watch, drop: e.target.value })}
                  />
                </label>
              </div>
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={watch.allTimeLow}
                  onChange={(e) => setWatch({ ...watch, allTimeLow: e.target.checked })}
                />
                Bei neuem Tiefstpreis alarmieren
              </label>
              {watched && (
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={watch.enabled}
                    onChange={(e) => setWatch({ ...watch, enabled: e.target.checked })}
                  />
                  Watchlist-Eintrag aktiv
                </label>
              )}
              <label>
                Notiz
                <input
                  type="text"
                  placeholder="z. B. für Werkstatt"
                  value={watch.note}
                  onChange={(e) => setWatch({ ...watch, note: e.target.value })}
                />
              </label>
              <div className="button-row">
                <button type="button" className="btn btn-primary" onClick={saveWatch} disabled={savingWatch}>
                  {savingWatch ? 'Speichert …' : watched ? 'Alarm aktualisieren' : 'Zur Watchlist'}
                </button>
                {watched && (
                  <button type="button" className="btn btn-danger-ghost" onClick={removeWatch}>
                    <IconTrash size={16} /> Entfernen
                  </button>
                )}
              </div>
              <p className="muted small">
                Alarme landen in der Glocke und werden an aktive Kanäle (ntfy, Telegram, Discord, Webhook) gesendet.
              </p>
            </div>
          </div>

          {data.offers?.length > 0 && (
            <div className="detail-section">
              <div className="section-heading">
                <h4>Angebote / Quellen</h4>
                <span className="muted small">{data.offers.length} Einträge</span>
              </div>
              <div className="table-wrap">
                <table className="data-table compact">
                  <thead>
                    <tr>
                      <th>Quelle</th>
                      <th>Händler</th>
                      <th>Preis</th>
                      <th>Versand</th>
                      <th>Coins/Coupon</th>
                      <th>Lager</th>
                      <th>Stand</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.offers.map((entry) => (
                      <tr key={entry.id}>
                        <td><Badge tone="muted">{entry.source}</Badge></td>
                        <td>{entry.seller || '–'}</td>
                        <td>{money(entry.price)}</td>
                        <td>{money(entry.shipping)}</td>
                        <td>{money(Number(entry.coins_discount) + Number(entry.coupon_discount))}</td>
                        <td>{warehouseLabel(entry.warehouse)}</td>
                        <td>{fmtDate(entry.observed_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <p className="disclaimer">{calc.assumptions?.join(' ')}</p>
        </div>
      )}
    </Modal>
  )
}

export function AlternativesModal({ productId, open, onClose, categories }) {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)

  async function load() {
    if (!productId) return
    setLoading(true)
    setError('')
    setData(null)
    try {
      setData(await api(`/api/products/${productId}/alternatives?limit=12`))
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open) load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, productId])

  async function add(alt) {
    setBusyId(alt.product.id)
    try {
      await addProductToBasket(alt.product.id, { offerId: alt.offer?.id })
      toast.push('Alternative in den Warenkorb gelegt', 'ok')
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Gleiches Produkt günstiger" wide>
      {loading && <LoadingBlock label="Vergleiche Angebote …" />}
      {error && <ErrorBanner message={error} onRetry={load} />}
      {data && (
        <div className="alternatives">
          <div className="alt-reference">
            <div>
              <span className="muted small">Referenz</span>
              <strong>{data.reference.product.title}</strong>
              <div className="muted small">
                {categoryLabel(categories, data.reference.product.category)} · Suchbegriff: „{data.query}“
              </div>
            </div>
            <div className="alt-ref-price">
              <span className="muted small">Landed Cost</span>
              <strong>{money(data.reference.landed_cost)}</strong>
            </div>
          </div>
          {data.api_error && (
            <p className="muted small">
              API-Hinweis: {data.api_error} – es werden lokale Treffer angezeigt.
            </p>
          )}
          {data.alternatives.length === 0 ? (
            <div className="empty-inline">
              Keine günstigere Alternative gefunden. Ohne API-Zugang werden nur bereits erfasste Produkte verglichen.
            </div>
          ) : (
            <div className="alt-list">
              {data.alternatives.map((alt) => {
                const link = safeUrl(alt.product.url)
                return (
                  <div className="alt-card" key={alt.product.id}>
                    <div className="alt-main">
                      <div className="alt-title-row">
                        <strong>{alt.product.title}</strong>
                        <Badge tone={alt.similarity.confidence === 'hoch' ? 'good' : alt.similarity.confidence === 'mittel' ? 'warn' : 'muted'}>
                          {alt.similarity.confidence} · {Math.round(alt.similarity.similarity * 100)} %
                        </Badge>
                      </div>
                      <div className="muted small">
                        {alt.offer?.seller || 'Händler unbekannt'} · {warehouseLabel(alt.offer?.warehouse)} ·{' '}
                        {categoryLabel(categories, alt.product.category)}
                      </div>
                      <div className="reason-row">
                        {alt.similarity.reasons.map((reason) => (
                          <span className="chip" key={reason}>{reason}</span>
                        ))}
                      </div>
                    </div>
                    <div className="alt-pricing">
                      <span className="muted small">Landed Cost</span>
                      <strong>{money(alt.landed_cost)}</strong>
                      <Badge tone="good">− {money(alt.cheaper_by)}</Badge>
                    </div>
                    <div className="alt-actions">
                      {link && (
                        <a className="btn btn-ghost btn-sm" href={link} target="_blank" rel="noreferrer noopener">
                          <IconExternal size={15} />
                        </a>
                      )}
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => add(alt)} disabled={busyId === alt.product.id}>
                        <IconCart size={15} /> {busyId === alt.product.id ? '…' : 'Korb'}
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
          <p className="disclaimer">
            Ähnlichkeit basiert auf Titelbegriffen, Modellnummern, GTIN und Warenart. Bitte vor dem Kauf technische Daten prüfen.
          </p>
        </div>
      )}
    </Modal>
  )
}

const emptyCapture = {
  url: '',
  title: '',
  price: '',
  shipping: '',
  original_price: '',
  coins_discount: '',
  coupon_discount: '',
  category: '',
  warehouse: 'CN',
  vat_included: true,
  seller: '',
}

export function CaptureModal({ open, onClose, categories, onCreated }) {
  const toast = useToast()
  const [form, setForm] = useState(emptyCapture)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (open) {
      setForm(emptyCapture)
      setError('')
    }
  }, [open])

  function update(key, value) {
    setForm((current) => ({ ...current, [key]: value }))
  }

  async function submit(event) {
    event.preventDefault()
    setSaving(true)
    setError('')
    const price = num(form.price)
    if (!form.url.trim() || !form.title.trim() || price === null) {
      setError('URL, Titel und Preis sind Pflichtfelder.')
      setSaving(false)
      return
    }
    const payload = {
      url: form.url.trim(),
      title: form.title.trim(),
      price,
      shipping: num(form.shipping) ?? 0,
      coins_discount: num(form.coins_discount) ?? 0,
      coupon_discount: num(form.coupon_discount) ?? 0,
      warehouse: form.warehouse,
      vat_included: form.vat_included,
      seller: form.seller.trim(),
    }
    const original = num(form.original_price)
    if (original !== null) payload.original_price = original
    if (form.category) payload.category = form.category
    try {
      const result = await api('/api/products', { method: 'POST', body: payload })
      toast.push(result.created ? 'Produkt erfasst' : 'Angebot aktualisiert', 'ok')
      onCreated?.(result)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Produkt manuell erfassen" wide>
      <form className="form-stack" onSubmit={submit}>
        <ErrorBanner message={error} />
        <div className="form-grid two">
          <label className="span-2">
            AliExpress-Produkt-URL
            <input
              type="url"
              required
              placeholder="https://www.aliexpress.com/item/100500...html"
              value={form.url}
              onChange={(e) => update('url', e.target.value)}
            />
            <small>Kurzlinks (a.aliexpress.com/_…) bitte erst im Browser öffnen; Preise in EUR.</small>
          </label>
          <label className="span-2">
            Titel
            <input type="text" required value={form.title} onChange={(e) => update('title', e.target.value)} />
          </label>
          <label>
            Preis (€)
            <input type="number" required min="0" step="0.01" value={form.price} onChange={(e) => update('price', e.target.value)} />
          </label>
          <label>
            Versand (€)
            <input type="number" min="0" step="0.01" value={form.shipping} onChange={(e) => update('shipping', e.target.value)} />
          </label>
          <label>
            Coins-Rabatt (€)
            <input type="number" min="0" step="0.01" value={form.coins_discount} onChange={(e) => update('coins_discount', e.target.value)} />
          </label>
          <label>
            Coupon-Rabatt (€)
            <input type="number" min="0" step="0.01" value={form.coupon_discount} onChange={(e) => update('coupon_discount', e.target.value)} />
          </label>
          <label>
            Warenart (Zoll)
            <select value={form.category} onChange={(e) => update('category', e.target.value)}>
              <option value="">Automatisch aus Titel</option>
              {(categories || []).map((cat) => (
                <option key={cat.code} value={cat.code}>{cat.label}</option>
              ))}
            </select>
          </label>
          <label>
            Lager
            <select value={form.warehouse} onChange={(e) => update('warehouse', e.target.value)}>
              <option value="CN">China-Lager</option>
              <option value="EU">EU-Lager</option>
            </select>
          </label>
          <label>
            Händler (optional)
            <input type="text" value={form.seller} onChange={(e) => update('seller', e.target.value)} />
          </label>
          <label>
            Originalpreis (optional, nur Hinweis)
            <input type="number" min="0" step="0.01" value={form.original_price} onChange={(e) => update('original_price', e.target.value)} />
          </label>
        </div>
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={form.vat_included}
            onChange={(e) => update('vat_included', e.target.checked)}
          />
          Einfuhrumsatzsteuer ist im Preis enthalten (IOSS / Checkout)
        </label>
        <div className="button-row right">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Abbrechen</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? 'Speichert …' : 'Produkt speichern'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
