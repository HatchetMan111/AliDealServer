import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { fmtDate, money, num, regimeText, warehouseLabel } from '../utils.js'
import { CostBreakdown } from '../components/products.jsx'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  IconAlert,
  IconCart,
  IconCheck,
  IconLayers,
  IconPlus,
  IconRefresh,
  IconTrash,
  LoadingBlock,
  useToast,
} from '../components/ui.jsx'

const emptyItem = {
  title: '',
  unit_price: '',
  quantity: '1',
  shipping: '',
  coins_discount: '',
  coupon_discount: '',
  category: 'other',
  warehouse: 'CN',
  vat_included: true,
}

function ItemRow({ item, calcItem, draft, categories, onChange, onSave, onDelete, saving }) {
  const dirty = draft && (
    draft.title !== item.title ||
    String(draft.unit_price) !== String(item.unit_price) ||
    String(draft.quantity) !== String(item.quantity) ||
    String(draft.shipping) !== String(item.shipping) ||
    String(draft.coins_discount) !== String(item.coins_discount) ||
    String(draft.coupon_discount) !== String(item.coupon_discount) ||
    draft.category !== item.category ||
    draft.warehouse !== item.warehouse ||
    Boolean(draft.vat_included) !== Boolean(item.vat_included)
  )
  const values = draft || item
  return (
    <div className="basket-item">
      <div className="basket-item-head">
        <input
          className="item-title-input"
          type="text"
          value={values.title}
          onChange={(e) => onChange('title', e.target.value)}
          aria-label="Titel"
        />
        <button type="button" className="icon-btn danger" onClick={onDelete} title="Position entfernen" aria-label="Position entfernen">
          <IconTrash size={16} />
        </button>
      </div>
      <div className="item-fields">
        <label>
          Preis/Stück (€)
          <input type="number" min="0" step="0.01" value={values.unit_price} onChange={(e) => onChange('unit_price', e.target.value)} />
        </label>
        <label>
          Menge
          <input type="number" min="1" step="1" value={values.quantity} onChange={(e) => onChange('quantity', e.target.value)} />
        </label>
        <label>
          Versand (€)
          <input type="number" min="0" step="0.01" value={values.shipping} onChange={(e) => onChange('shipping', e.target.value)} />
        </label>
        <label>
          Coins (€)
          <input type="number" min="0" step="0.01" value={values.coins_discount} onChange={(e) => onChange('coins_discount', e.target.value)} />
        </label>
        <label>
          Coupon (€)
          <input type="number" min="0" step="0.01" value={values.coupon_discount} onChange={(e) => onChange('coupon_discount', e.target.value)} />
        </label>
        <label>
          Warenart
          <select value={values.category} onChange={(e) => onChange('category', e.target.value)}>
            {(categories || []).map((cat) => (
              <option key={cat.code} value={cat.code}>{cat.label}</option>
            ))}
          </select>
        </label>
        <label>
          Lager
          <select value={values.warehouse} onChange={(e) => onChange('warehouse', e.target.value)}>
            <option value="CN">China</option>
            <option value="EU">EU</option>
          </select>
        </label>
        <label className="checkbox-inline item-vat">
          <input
            type="checkbox"
            checked={Boolean(values.vat_included)}
            onChange={(e) => onChange('vat_included', e.target.checked)}
          />
          MwSt. enthalten
        </label>
      </div>
      <div className="basket-item-foot">
        <span className="muted small">
          {calcItem
            ? `Landed Cost dieser Position: ${money(calcItem.landed_cost)} (Zoll ${money(calcItem.duty)}, Gebühr ${money(calcItem.handling)}${calcItem.vat_due ? `, MwSt. offen ${money(calcItem.vat_due)}` : ''})`
            : '–'}
        </span>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onSave} disabled={!dirty || saving}>
          {saving ? '…' : dirty ? 'Übernehmen' : 'Gespeichert'}
        </button>
      </div>
    </div>
  )
}

export default function Optimizer({ categories, onOpenSettings }) {
  const toast = useToast()
  const [baskets, setBaskets] = useState([])
  const [selectedId, setSelectedId] = useState(() => {
    const saved = window.localStorage.getItem('alideals.basket')
    return saved ? Number(saved) : null
  })
  const [detail, setDetail] = useState(null)
  const [products, setProducts] = useState([])
  const [drafts, setDrafts] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [newBasketName, setNewBasketName] = useState('')
  const [manual, setManual] = useState(emptyItem)
  const [productPick, setProductPick] = useState({ product_id: '', quantity: '1' })
  const [savingItem, setSavingItem] = useState(null)
  const [adding, setAdding] = useState(false)
  const [showAdd, setShowAdd] = useState(false)

  const loadDetail = useCallback(async (id) => {
    if (!id) {
      setDetail(null)
      setDrafts({})
      return
    }
    const result = await api(`/api/baskets/${id}`)
    setDetail(result)
    setDrafts(Object.fromEntries((result.items || []).map((item) => [item.id, { ...item }])))
    window.localStorage.setItem('alideals.basket', String(id))
  }, [])

  const loadAll = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [basketData, productData] = await Promise.all([
        api('/api/baskets'),
        api('/api/products?limit=200'),
      ])
      const list = basketData.items || []
      setBaskets(list)
      setProducts(productData.items || [])
      let nextId = selectedId
      if (!list.some((basket) => basket.id === nextId)) nextId = list[0]?.id ?? null
      setSelectedId(nextId)
      await loadDetail(nextId)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [loadDetail, selectedId])

  useEffect(() => {
    loadAll()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function selectBasket(id) {
    setSelectedId(id)
    try {
      await loadDetail(id)
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function createBasket(event) {
    event.preventDefault()
    const name = newBasketName.trim() || 'Mein Warenkorb'
    try {
      const result = await api('/api/baskets', { method: 'POST', body: { name } })
      setNewBasketName('')
      const list = await api('/api/baskets')
      setBaskets(list.items || [])
      const id = result.basket.id
      setSelectedId(id)
      await loadDetail(id)
      setShowAdd(true)
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function deleteBasket() {
    if (!selectedId || !window.confirm('Warenkorb wirklich löschen?')) return
    try {
      await api(`/api/baskets/${selectedId}`, { method: 'DELETE' })
      toast.push('Warenkorb gelöscht', 'ok')
      setSelectedId(null)
      const list = await api('/api/baskets')
      setBaskets(list.items || [])
      const nextId = list.items?.[0]?.id ?? null
      setSelectedId(nextId)
      await loadDetail(nextId)
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  function updateDraft(itemId, key, value) {
    setDrafts((current) => ({ ...current, [itemId]: { ...current[itemId], [key]: value } }))
  }

  async function saveItem(itemId) {
    const draft = drafts[itemId]
    if (!draft) return
    setSavingItem(itemId)
    try {
      const body = {
        title: draft.title.trim(),
        unit_price: num(draft.unit_price) ?? 0,
        quantity: Math.max(1, Math.round(num(draft.quantity) ?? 1)),
        shipping: num(draft.shipping) ?? 0,
        coins_discount: num(draft.coins_discount) ?? 0,
        coupon_discount: num(draft.coupon_discount) ?? 0,
        category: draft.category,
        warehouse: draft.warehouse,
        vat_included: Boolean(draft.vat_included),
      }
      const result = await api(`/api/baskets/${selectedId}/items/${itemId}`, { method: 'PATCH', body })
      setDetail(result)
      setDrafts(Object.fromEntries((result.items || []).map((item) => [item.id, { ...item }])))
      toast.push('Position aktualisiert', 'ok')
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingItem(null)
    }
  }

  async function deleteItem(itemId) {
    try {
      const result = await api(`/api/baskets/${selectedId}/items/${itemId}`, { method: 'DELETE' })
      setDetail(result)
      setDrafts(Object.fromEntries((result.items || []).map((item) => [item.id, { ...item }])))
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function addManual(event) {
    event.preventDefault()
    const price = num(manual.unit_price)
    if (!manual.title.trim() || price === null) {
      toast.push('Titel und Preis sind erforderlich', 'error')
      return
    }
    setAdding(true)
    try {
      const result = await api(`/api/baskets/${selectedId}/items`, {
        method: 'POST',
        body: {
          title: manual.title.trim(),
          unit_price: price,
          quantity: Math.max(1, Math.round(num(manual.quantity) ?? 1)),
          shipping: num(manual.shipping) ?? 0,
          coins_discount: num(manual.coins_discount) ?? 0,
          coupon_discount: num(manual.coupon_discount) ?? 0,
          category: manual.category,
          warehouse: manual.warehouse,
          vat_included: manual.vat_included,
        },
      })
      setDetail(result)
      setDrafts(Object.fromEntries((result.items || []).map((item) => [item.id, { ...item }])))
      setManual(emptyItem)
      toast.push('Position hinzugefügt', 'ok')
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setAdding(false)
    }
  }

  async function addFromProduct(event) {
    event.preventDefault()
    const productId = Number(productPick.product_id)
    if (!productId) {
      toast.push('Bitte Produkt auswählen', 'error')
      return
    }
    setAdding(true)
    try {
      const result = await api(`/api/baskets/${selectedId}/items`, {
        method: 'POST',
        body: { product_id: productId, quantity: Math.max(1, Math.round(num(productPick.quantity) ?? 1)) },
      })
      setDetail(result)
      setDrafts(Object.fromEntries((result.items || []).map((item) => [item.id, { ...item }])))
      toast.push('Produkt in den Warenkorb gelegt', 'ok')
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setAdding(false)
    }
  }

  const calc = detail?.calculation
  const calcById = useMemo(() => {
    const map = {}
    for (const entry of calc?.items || []) map[entry.id] = entry
    return map
  }, [calc])

  const cnNet = useMemo(() => {
    if (!calc) return 0
    return (calc.categories || [])
      .filter((cat) => cat.warehouse === 'CN')
      .reduce((sum, cat) => sum + Number(cat.goods_net || 0), 0)
  }, [calc])

  const thresholdPct = calc && calc.regime === 'low' ? Math.min(100, (cnNet / calc.threshold) * 100) : 100

  if (loading && baskets.length === 0) {
    return <div className="page"><LoadingBlock label="Lade Warenkörbe …" /></div>
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Zoll-Optimierer</h1>
          <p className="muted">
            Gleiche Warenart bündeln, EU-Lager nutzen, Coins/Coupons anrechnen – Gesamtkosten ehrlich vergleichen.
          </p>
        </div>
        <div className="button-row">
          <button type="button" className="btn btn-secondary btn-sm" onClick={loadAll}>
            <IconRefresh size={15} /> Aktualisieren
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onOpenSettings}>
            Zollregeln bearbeiten
          </button>
        </div>
      </div>

      <ErrorBanner message={error} onRetry={loadAll} />

      <div className="basket-toolbar">
        <label>
          Warenkorb
          <select value={selectedId ?? ''} onChange={(e) => selectBasket(Number(e.target.value))}>
            {baskets.length === 0 && <option value="">– keiner –</option>}
            {baskets.map((basket) => (
              <option key={basket.id} value={basket.id}>
                {basket.name} ({basket.item_count} Positionen, {money(basket.landed_cost)})
              </option>
            ))}
          </select>
        </label>
        <form className="inline-form" onSubmit={createBasket}>
          <input
            type="text"
            placeholder="Neuer Warenkorb"
            value={newBasketName}
            onChange={(e) => setNewBasketName(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary btn-sm"><IconPlus size={15} /> Anlegen</button>
        </form>
        {selectedId && (
          <button type="button" className="btn btn-danger-ghost btn-sm" onClick={deleteBasket}>
            <IconTrash size={15} /> Warenkorb löschen
          </button>
        )}
      </div>

      {!selectedId ? (
        <EmptyState icon={<IconCart size={36} />} title="Noch kein Warenkorb">
          Lege oben einen Warenkorb an oder füge im Dealradar ein Produkt hinzu. Positionen unterschiedlicher Warenarten
          zahlen den Pauschalzoll jeweils separat – gleiche Warenarten teilen sich die Gebühr.
        </EmptyState>
      ) : (
        <div className="optimizer-layout">
          <div className="optimizer-main">
            {(detail?.items || []).length === 0 ? (
              <div className="empty-inline">
                Der Warenkorb ist leer. Füge Positionen manuell, aus deinen erfassten Produkten oder über das Dealradar hinzu.
              </div>
            ) : (
              <div className="basket-list">
                {detail.items.map((item) => (
                  <ItemRow
                    key={item.id}
                    item={item}
                    calcItem={calcById[item.id]}
                    draft={drafts[item.id]}
                    categories={categories}
                    saving={savingItem === item.id}
                    onChange={(key, value) => updateDraft(item.id, key, value)}
                    onSave={() => saveItem(item.id)}
                    onDelete={() => deleteItem(item.id)}
                  />
                ))}
              </div>
            )}

            <div className="add-panel">
              <button type="button" className="btn btn-secondary" onClick={() => setShowAdd((v) => !v)}>
                <IconPlus size={16} /> {showAdd ? 'Hinzufügen ausblenden' : 'Position hinzufügen'}
              </button>
              {showAdd && (
                <div className="add-forms">
                  <form className="form-stack add-card" onSubmit={addFromProduct}>
                    <h4><IconLayers size={16} /> Aus erfasstem Produkt</h4>
                    <label>
                      Produkt
                      <select value={productPick.product_id} onChange={(e) => setProductPick({ ...productPick, product_id: e.target.value })}>
                        <option value="">– auswählen –</option>
                        {products.map((entry) => (
                          <option key={entry.product.id} value={entry.product.id}>
                            {entry.product.title.slice(0, 70)} – {money(entry.calculation?.totals?.landed_cost)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Menge
                      <input type="number" min="1" step="1" value={productPick.quantity} onChange={(e) => setProductPick({ ...productPick, quantity: e.target.value })} />
                    </label>
                    <button type="submit" className="btn btn-secondary" disabled={adding}>Hinzufügen</button>
                  </form>

                  <form className="form-stack add-card" onSubmit={addManual}>
                    <h4><IconPlus size={16} /> Manuelle Position</h4>
                    <label>
                      Titel
                      <input type="text" required value={manual.title} onChange={(e) => setManual({ ...manual, title: e.target.value })} />
                    </label>
                    <div className="form-grid two">
                      <label>
                        Preis/Stück (€)
                        <input type="number" required min="0" step="0.01" value={manual.unit_price} onChange={(e) => setManual({ ...manual, unit_price: e.target.value })} />
                      </label>
                      <label>
                        Menge
                        <input type="number" min="1" step="1" value={manual.quantity} onChange={(e) => setManual({ ...manual, quantity: e.target.value })} />
                      </label>
                      <label>
                        Versand (€)
                        <input type="number" min="0" step="0.01" value={manual.shipping} onChange={(e) => setManual({ ...manual, shipping: e.target.value })} />
                      </label>
                      <label>
                        Warenart
                        <select value={manual.category} onChange={(e) => setManual({ ...manual, category: e.target.value })}>
                          {(categories || []).map((cat) => (
                            <option key={cat.code} value={cat.code}>{cat.label}</option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Lager
                        <select value={manual.warehouse} onChange={(e) => setManual({ ...manual, warehouse: e.target.value })}>
                          <option value="CN">China</option>
                          <option value="EU">EU</option>
                        </select>
                      </label>
                      <label className="checkbox-inline item-vat">
                        <input type="checkbox" checked={manual.vat_included} onChange={(e) => setManual({ ...manual, vat_included: e.target.checked })} />
                        MwSt. enthalten
                      </label>
                    </div>
                    <button type="submit" className="btn btn-primary" disabled={adding}>Position hinzufügen</button>
                  </form>
                </div>
              )}
            </div>
          </div>

          <aside className="optimizer-result">
            {calc && (
              <>
                <div className="result-hero">
                  <div>
                    <span className="muted small">Gesamtkosten (Landed Cost)</span>
                    <div className="big-price">{money(calc.totals.landed_cost)}</div>
                    <div className="muted small">Stand {fmtDate(calc.as_of, false)} · {calc.profile.country}</div>
                  </div>
                  <Badge tone={calc.regime === 'high' ? 'warn' : calc.regime === 'low' ? 'good' : 'muted'}>
                    {regimeText(calc)}
                  </Badge>
                </div>

                {calc.regime !== 'none' && (
                  <div className="threshold-box">
                    <div className="threshold-head">
                      <span>Warenwert für die {money(calc.threshold, 0)}-€-Grenze</span>
                      <strong>{money(cnNet)}</strong>
                    </div>
                    <div className="progress">
                      <span style={{ width: `${thresholdPct}%` }} className={calc.regime === 'high' ? 'is-over' : ''} />
                    </div>
                    <small className="muted">
                      {calc.regime === 'low'
                        ? `Noch ${money(Math.max(0, calc.threshold - cnNet))} bis zur prozentualen Zollberechnung.`
                        : `Grenze überschritten um ${money(cnNet - calc.threshold)}.`}
                    </small>
                  </div>
                )}

                <CostBreakdown calc={calc} />

                {calc.warnings?.length > 0 && (
                  <ul className="warning-list">
                    {calc.warnings.map((warning) => (
                      <li key={warning}><IconAlert size={14} /> {warning}</li>
                    ))}
                  </ul>
                )}

                {calc.categories?.length > 0 && (
                  <div className="result-block">
                    <h4>Je Warenart</h4>
                    <div className="table-wrap">
                      <table className="data-table compact">
                        <thead>
                          <tr>
                            <th>Warenart</th>
                            <th>Lager</th>
                            <th>Pos.</th>
                            <th>Warenwert netto</th>
                            <th>Zoll</th>
                            <th>Gebühr</th>
                            <th>MwSt. offen</th>
                          </tr>
                        </thead>
                        <tbody>
                          {calc.categories.map((cat) => (
                            <tr key={`${cat.warehouse}-${cat.code}`}>
                              <td>{cat.label}{cat.regime === 'high' ? ` (${cat.duty_rate} %)` : ''}</td>
                              <td>{cat.warehouse}</td>
                              <td>{cat.item_count}</td>
                              <td>{money(cat.goods_net)}</td>
                              <td>{money(cat.duty)}</td>
                              <td>{money(cat.handling)}</td>
                              <td>{money(cat.vat_due)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {calc.optimizer?.bundle_opportunities?.length > 0 && (
                  <div className="result-block">
                    <h4>Bündelung & Grenzkosten</h4>
                    <div className="bundle-list">
                      {calc.optimizer.bundle_opportunities.map((entry) => (
                        <div className="bundle-card" key={entry.category}>
                          <div>
                            <strong>{entry.label}</strong>
                            <span className="muted small">
                              {entry.units} Teil(e) · Gebühr je Warenart {money(entry.fee_per_category)}
                            </span>
                          </div>
                          <div className="bundle-figures">
                            {entry.bundle_saving_if_combining_units > 0 ? (
                              <Badge tone="good">bis {money(entry.bundle_saving_if_combining_units)} sparen</Badge>
                            ) : (
                              <Badge tone="muted">keine Bündel-Ersparnis</Badge>
                            )}
                            <span className="muted small">
                              weiterer Artikel gleicher Warenart: +{money(entry.additional_same_category_import_fees)} Einfuhrgebühren
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {calc.optimizer?.suggestions?.length > 0 && (
                  <div className="result-block">
                    <h4>Empfehlungen</h4>
                    <ul className="suggestion-list">
                      {calc.optimizer.suggestions.map((suggestion) => (
                        <li key={suggestion}><IconCheck size={15} /> {suggestion}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <p className="policy-note">{calc.optimizer?.policy_note}</p>
                <details className="assumptions">
                  <summary>Annahmen & Zollregel {calc.rule?.name}</summary>
                  <ul>
                    {calc.assumptions?.map((assumption) => (
                      <li key={assumption}>{assumption}</li>
                    ))}
                  </ul>
                  {calc.rule?.source_url && (
                    <a href={calc.rule.source_url} target="_blank" rel="noreferrer noopener">Quelle der Regel öffnen</a>
                  )}
                </details>
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  )
}
