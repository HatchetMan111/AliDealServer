import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import {
  categoryLabel,
  money,
  regimeText,
  safeUrl,
  warehouseLabel,
} from '../utils.js'
import {
  AlternativesModal,
  CaptureModal,
  ProductDetailModal,
  addProductToBasket,
} from '../components/products.jsx'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  IconCart,
  IconEye,
  IconLayers,
  IconPlus,
  IconRefresh,
  IconSearch,
  LoadingBlock,
  ScoreBadge,
  Sparkline,
  useToast,
} from '../components/ui.jsx'

const defaultFilters = {
  q: '',
  category: '',
  warehouse: '',
  max_landed: '',
  min_score: '',
  watched: false,
}

export default function Dashboard({ categories, onOpenSettings, onGoBasket }) {
  const toast = useToast()
  const [filters, setFilters] = useState(defaultFilters)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [captureOpen, setCaptureOpen] = useState(false)
  const [detailId, setDetailId] = useState(null)
  const [alternativesId, setAlternativesId] = useState(null)
  const [busyId, setBusyId] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams()
      if (filters.q.trim()) params.set('q', filters.q.trim())
      if (filters.category) params.set('category', filters.category)
      if (filters.warehouse) params.set('warehouse', filters.warehouse)
      if (filters.max_landed !== '') params.set('max_landed', filters.max_landed)
      if (filters.min_score !== '') params.set('min_score', filters.min_score)
      if (filters.watched) params.set('watched', 'true')
      params.set('limit', '120')
      const result = await api(`/api/products?${params.toString()}`)
      setItems(result.items || [])
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [filters])

  useEffect(() => {
    const timer = window.setTimeout(load, 220)
    return () => window.clearTimeout(timer)
  }, [load])

  const stats = useMemo(() => {
    if (!items.length) return null
    const best = items.reduce((a, b) => (Number(b.score?.score || 0) > Number(a.score?.score || 0) ? b : a))
    const cheapest = items.reduce((a, b) =>
      Number(b.calculation?.totals?.landed_cost || Infinity) < Number(a.calculation?.totals?.landed_cost || Infinity) ? b : a,
    )
    const euCount = items.filter((item) => item.offer?.warehouse === 'EU').length
    return {
      count: items.length,
      bestScore: best.score?.score ?? 0,
      cheapestLanded: cheapest.calculation?.totals?.landed_cost,
      euCount,
    }
  }, [items])

  async function addToBasket(entry) {
    setBusyId(entry.product.id)
    try {
      await addProductToBasket(entry.product.id, { offerId: entry.offer?.id })
      toast.push('In den Warenkorb gelegt', 'ok')
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  function resetFilters() {
    setFilters(defaultFilters)
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Dealradar</h1>
          <p className="muted">
            Gesamtkosten bis zur Haustür inklusive Versand, Zoll und offener Einfuhrumsatzsteuer.
          </p>
        </div>
        <div className="button-row">
          <button type="button" className="btn btn-secondary" onClick={load}>
            <IconRefresh size={16} /> Aktualisieren
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setCaptureOpen(true)}>
            <IconPlus size={16} /> Produkt erfassen
          </button>
        </div>
      </div>

      {stats && (
        <div className="stat-row">
          <div className="stat-card">
            <span>Erfasste Produkte</span>
            <strong>{stats.count}</strong>
            <small>{stats.euCount} aus EU-Lager</small>
          </div>
          <div className="stat-card">
            <span>Bester Score</span>
            <strong>{stats.bestScore}</strong>
            <small>Rabatt, Verkäufer, Einfuhrvorteil</small>
          </div>
          <div className="stat-card">
            <span>Günstigste Landed Cost</span>
            <strong>{money(stats.cheapestLanded)}</strong>
            <small>inkl. aller geschätzter Kosten</small>
          </div>
          <div className="stat-card stat-hint">
            <span>Automatik</span>
            <strong>Cron</strong>
            <small>
              API-Zugang in den <button type="button" className="link-btn" onClick={onOpenSettings}>Einstellungen</button> hinterlegen.
            </small>
          </div>
        </div>
      )}

      <div className="filter-bar">
        <div className="search-field">
          <IconSearch size={17} />
          <input
            type="search"
            placeholder="Titel oder Kategorie durchsuchen …"
            value={filters.q}
            onChange={(e) => setFilters({ ...filters, q: e.target.value })}
          />
        </div>
        <select value={filters.category} onChange={(e) => setFilters({ ...filters, category: e.target.value })} aria-label="Warenart">
          <option value="">Alle Warenarten</option>
          {(categories || []).map((cat) => (
            <option key={cat.code} value={cat.code}>{cat.label}</option>
          ))}
        </select>
        <select value={filters.warehouse} onChange={(e) => setFilters({ ...filters, warehouse: e.target.value })} aria-label="Lager">
          <option value="">Alle Lager</option>
          <option value="CN">China-Lager</option>
          <option value="EU">EU-Lager</option>
        </select>
        <input
          type="number"
          min="0"
          step="1"
          placeholder="Max. Landed €"
          value={filters.max_landed}
          onChange={(e) => setFilters({ ...filters, max_landed: e.target.value })}
          aria-label="Maximale Landed Cost"
        />
        <select value={filters.min_score} onChange={(e) => setFilters({ ...filters, min_score: e.target.value })} aria-label="Mindestscore">
          <option value="">Jeder Score</option>
          <option value="40">Score ≥ 40</option>
          <option value="60">Score ≥ 60</option>
          <option value="75">Score ≥ 75</option>
        </select>
        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={filters.watched}
            onChange={(e) => setFilters({ ...filters, watched: e.target.checked })}
          />
          Nur Watchlist
        </label>
        {(filters.q || filters.category || filters.warehouse || filters.max_landed !== '' || filters.min_score !== '' || filters.watched) && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={resetFilters}>Zurücksetzen</button>
        )}
      </div>

      <ErrorBanner message={error} onRetry={load} />

      {loading && items.length === 0 ? (
        <LoadingBlock />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<IconLayers size={36} />}
          title="Noch keine Produkte"
          action={
            <div className="button-row center">
              <button type="button" className="btn btn-primary" onClick={() => setCaptureOpen(true)}>
                <IconPlus size={16} /> Erstes Produkt erfassen
              </button>
              <button type="button" className="btn btn-secondary" onClick={onOpenSettings}>
                Erweiterung einrichten
              </button>
            </div>
          }
        >
          Erfasse eine AliExpress-Produktseite per Chrome-Erweiterung oder manuell. Danach berechnet AliDeals
          Landed Cost, Zoll-Optimierung und Preisalarme.
        </EmptyState>
      ) : (
        <div className="product-grid">
          {items.map((entry) => {
            const { product, offer, calculation, score, history, watch } = entry
            const link = safeUrl(product.url)
            const discount = Number(offer?.coins_discount || 0) + Number(offer?.coupon_discount || 0)
            const t = calculation.totals
            return (
              <article className="product-card" key={product.id}>
                <div className="product-media">
                  {product.image_url ? (
                    <img src={product.image_url} alt="" loading="lazy" />
                  ) : (
                    <div className="media-placeholder"><IconLayers size={30} /></div>
                  )}
                  <div className="media-badges">
                    <Badge tone={offer?.warehouse === 'EU' ? 'good' : 'muted'}>{warehouseLabel(offer?.warehouse)}</Badge>
                    {watch && <Badge tone="good">beobachtet</Badge>}
                  </div>
                </div>
                <div className="product-body">
                  <div className="product-topline">
                    <span className="muted small">{categoryLabel(categories, product.category)}</span>
                    <ScoreBadge score={score} />
                  </div>
                  <button type="button" className="product-title" onClick={() => setDetailId(product.id)}>
                    {product.title}
                  </button>
                  <div className="product-meta muted small">
                    {offer?.seller || 'Händler unbekannt'}
                    {offer?.rating ? ` · ★ ${Number(offer.rating).toFixed(1)}` : ''}
                    {offer?.orders ? ` · ${offer.orders} Bestellungen` : ''}
                  </div>
                  <div className="product-price-row">
                    <div>
                      <div className="landed-price">{money(t.landed_cost)}</div>
                      <div className="muted small">
                        {money(offer.price)} + {money(offer.shipping)} Versand
                        {discount > 0 ? ` − ${money(discount)} Coins/Coupon` : ''}
                      </div>
                    </div>
                    <Sparkline history={history} />
                  </div>
                  <div className="product-fees">
                    <span className="fee-chip">Zoll {money(t.duty)}</span>
                    <span className="fee-chip">Gebühr {money(t.handling)}</span>
                    <span className="fee-chip">
                      {offer?.vat_included ? 'MwSt. enthalten' : `MwSt. offen ${money(t.vat_due)}`}
                    </span>
                  </div>
                  <div className="product-regime muted small">{regimeText(calculation)}</div>
                  {calculation.warnings?.length > 0 && (
                    <div className="product-warning">{calculation.warnings[0]}</div>
                  )}
                </div>
                <div className="product-actions">
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDetailId(product.id)}>
                    Details
                  </button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAlternativesId(product.id)}>
                    <IconEye size={15} /> Günstiger
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => addToBasket(entry)}
                    disabled={busyId === product.id}
                  >
                    <IconCart size={15} /> {busyId === product.id ? '…' : 'Korb'}
                  </button>
                  {link && (
                    <a className="icon-btn" href={link} target="_blank" rel="noreferrer noopener" title="Auf AliExpress öffnen">
                      ↗
                    </a>
                  )}
                </div>
              </article>
            )
          })}
        </div>
      )}

      <CaptureModal
        open={captureOpen}
        onClose={() => setCaptureOpen(false)}
        categories={categories}
        onCreated={(result) => {
          load()
          setDetailId(result.product.id)
        }}
      />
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
      {onGoBasket && items.length > 0 && (
        <button type="button" className="floating-basket" onClick={onGoBasket}>
          <IconCart size={17} /> Zum Zoll-Optimierer
        </button>
      )}
    </div>
  )
}
