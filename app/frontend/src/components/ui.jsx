import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { money, scoreTone } from '../utils.js'

function Svg({ children, size = 18, ...props }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      {children}
    </svg>
  )
}

export const LogoMark = ({ size = 30 }) => (
  <Svg size={size} strokeWidth="1.6">
    <circle cx="12" cy="12" r="9" />
    <circle cx="12" cy="12" r="5" />
    <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
    <path d="M12 3v3M12 18v3M3 12h3M18 12h3" />
    <path d="M15.5 8.5l2-2" />
  </Svg>
)
export const IconGrid = (p) => (
  <Svg {...p}><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></Svg>
)
export const IconEye = (p) => (
  <Svg {...p}><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" /><circle cx="12" cy="12" r="3" /></Svg>
)
export const IconCart = (p) => (
  <Svg {...p}><path d="M3 4h2l2.2 10.2a2 2 0 002 1.6h7.7a2 2 0 001.9-1.4L21 7H6" /><circle cx="10" cy="20" r="1.3" /><circle cx="17" cy="20" r="1.3" /></Svg>
)
export const IconClock = (p) => (
  <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3.2 2" /></Svg>
)
export const IconSettings = (p) => (
  <Svg {...p}><circle cx="12" cy="12" r="3.2" /><path d="M19.4 15a1.7 1.7 0 00.34 1.87l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.7 1.7 0 00-1.87-.34 1.7 1.7 0 00-1 1.55V21a2 2 0 11-4 0v-.09a1.7 1.7 0 00-1.11-1.55 1.7 1.7 0 00-1.87.34l-.06.06a2 2 0 11-2.83-2.83l.06-.06A1.7 1.7 0 004.6 15a1.7 1.7 0 00-1.55-1H3a2 2 0 110-4h.09A1.7 1.7 0 004.64 8.9a1.7 1.7 0 00-.34-1.87l-.06-.06a2 2 0 112.83-2.83l.06.06a1.7 1.7 0 001.87.34H9a1.7 1.7 0 001-1.55V3a2 2 0 114 0v.09a1.7 1.7 0 001 1.55 1.7 1.7 0 001.87-.34l.06-.06a2 2 0 112.83 2.83l-.06.06a1.7 1.7 0 00-.34 1.87V9a1.7 1.7 0 001.55 1H21a2 2 0 110 4h-.09a1.7 1.7 0 00-1.51 1z" /></Svg>
)
export const IconBell = (p) => (
  <Svg {...p}><path d="M18 8a6 6 0 10-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" /><path d="M10.3 21a2 2 0 003.4 0" /></Svg>
)
export const IconSun = (p) => (
  <Svg {...p}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></Svg>
)
export const IconMoon = (p) => (
  <Svg {...p}><path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z" /></Svg>
)
export const IconPlus = (p) => <Svg {...p}><path d="M12 5v14M5 12h14" /></Svg>
export const IconX = (p) => <Svg {...p}><path d="M6 6l12 12M18 6L6 18" /></Svg>
export const IconSearch = (p) => <Svg {...p}><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></Svg>
export const IconExternal = (p) => <Svg {...p}><path d="M14 3h7v7M10 14L21 3M21 14v5a2 2 0 01-2 2H5a2 2 0 01-2-2V5a2 2 0 012-2h5" /></Svg>
export const IconTrash = (p) => <Svg {...p}><path d="M3 6h18M8 6V4h8v2M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6M10 11v6M14 11v6" /></Svg>
export const IconPlay = (p) => <Svg {...p}><path d="M6 4l14 8-14 8V4z" /></Svg>
export const IconRefresh = (p) => <Svg {...p}><path d="M21 12a9 9 0 11-2.6-6.4" /><path d="M21 3v6h-6" /></Svg>
export const IconCopy = (p) => <Svg {...p}><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 012-2h9" /></Svg>
export const IconDownload = (p) => <Svg {...p}><path d="M12 3v12M7 10l5 5 5-5M4 21h16" /></Svg>
export const IconChevron = (p) => <Svg {...p}><path d="M6 9l6 6 6-6" /></Svg>
export const IconCheck = (p) => <Svg {...p}><path d="M4 12.5l5 5L20 6.5" /></Svg>
export const IconAlert = (p) => <Svg {...p}><path d="M12 3l10 18H2L12 3z" /><path d="M12 9v5M12 17.5v.2" /></Svg>
export const IconPackage = (p) => <Svg {...p}><path d="M21 8l-9-5-9 5v8l9 5 9-5V8z" /><path d="M3.3 8.2L12 13l8.7-4.8M12 13v9" /></Svg>
export const IconTrend = (p) => <Svg {...p}><path d="M3 17l6-6 4 4 8-8" /><path d="M15 7h6v6" /></Svg>
export const IconShield = (p) => <Svg {...p}><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z" /><path d="M9 12l2 2 4-4" /></Svg>
export const IconLayers = (p) => <Svg {...p}><path d="M12 3l9 5-9 5-9-5 9-5z" /><path d="M3 12l9 5 9-5M3 16l9 5 9-5" /></Svg>
export const IconEdit = (p) => <Svg {...p}><path d="M4 20h4L20 8l-4-4L4 16v4z" /><path d="M13.5 6.5l4 4" /></Svg>
export const IconInfo = (p) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8v.2" /></Svg>
export const IconLogout = (p) => <Svg {...p}><path d="M10 4H5a2 2 0 00-2 2v12a2 2 0 002 2h5" /><path d="M15 8l4 4-4 4M19 12H9" /></Svg>
export const IconArrow = (p) => <Svg {...p}><path d="M5 12h14M13 6l6 6-6 6" /></Svg>

export function Spinner({ small = false }) {
  return <span className={small ? 'spinner spinner-sm' : 'spinner'} aria-label="Lädt" />
}

export function LoadingBlock({ label = 'Wird geladen …' }) {
  return (
    <div className="loading-block">
      <Spinner />
      <span>{label}</span>
    </div>
  )
}

export function EmptyState({ icon, title, children, action }) {
  return (
    <div className="empty-state">
      {icon && <div className="empty-icon">{icon}</div>}
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}

export function ErrorBanner({ message, onRetry }) {
  if (!message) return null
  return (
    <div className="error-banner" role="alert">
      <IconAlert size={16} />
      <span>{message}</span>
      {onRetry && (
        <button type="button" className="btn btn-ghost btn-sm" onClick={onRetry}>
          Erneut versuchen
        </button>
      )}
    </div>
  )
}

export function Badge({ tone = 'muted', children, title }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  )
}

export function ScoreBadge({ score, confidence }) {
  if (!score) return null
  const value = Number(score.score ?? score)
  const conf = score.confidence || confidence
  return (
    <span className={`score-badge score-${scoreTone(value)}`} title={conf ? `Konfidenz: ${conf}` : undefined}>
      <strong>{value}</strong>
      <span>Score</span>
      {conf && <em>{conf}</em>}
    </span>
  )
}

export function Toggle({ checked, onChange, label, disabled = false }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={`toggle ${checked ? 'is-on' : ''}`}
      onClick={() => !disabled && onChange(!checked)}
      disabled={disabled}
    >
      <span className="toggle-knob" />
    </button>
  )
}

export function Modal({ open, onClose, title, children, footer, wide = false }) {
  const panelRef = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const onKey = (event) => {
      if (event.key === 'Escape') onClose?.()
    }
    document.addEventListener('keydown', onKey)
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = previous
    }
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="modal-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div
        className={`modal-panel ${wide ? 'modal-wide' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        ref={panelRef}
      >
        <div className="modal-head">
          <h2>{title}</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Schließen">
            <IconX />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

const ToastContext = createContext(null)

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const push = useCallback((message, tone = 'info') => {
    const id = `${Date.now()}-${Math.random}`
    setToasts((current) => [...current, { id, message, tone }])
    window.setTimeout(() => {
      setToasts((current) => current.filter((toast) => toast.id !== id))
    }, 5200)
  }, [])
  const value = useMemo(() => ({ push }), [push])
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast toast-${toast.tone}`}>
            {toast.tone === 'ok' && <IconCheck size={16} />}
            {toast.tone === 'error' && <IconAlert size={16} />}
            {toast.tone === 'info' && <IconInfo size={16} />}
            <span>{toast.message}</span>
            <button type="button" onClick={() => setToasts((c) => c.filter((t) => t.id !== toast.id))} aria-label="Schließen">
              <IconX size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  const context = useContext(ToastContext)
  return context || { push: () => {} }
}

export function Sparkline({ history, accessor = 'landed_cost', width = 112, height = 34 }) {
  const values = (history || [])
    .map((point) => Number(point[accessor] ?? point.landed_cost ?? point.price))
    .filter((value) => Number.isFinite(value))
  if (!values.length) return <span className="muted small">noch keine Historie</span>
  if (values.length === 1) {
    return (
      <svg width={width} height={height} className="sparkline" role="img" aria-label="Preisverlauf">
        <circle cx={width / 2} cy={height / 2} r="3" fill="currentColor" />
      </svg>
    )
  }
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const pad = 4
  const points = values.map((value, index) => {
    const x = pad + (index / (values.length - 1)) * (width - pad * 2)
    const y = pad + (1 - (value - min) / span) * (height - pad * 2)
    return [x, y]
  })
  const trendDown = values[values.length - 1] <= values[0]
  const line = points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const last = points[points.length - 1]
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className={`sparkline ${trendDown ? 'is-down' : 'is-up'}`}
      role="img"
      aria-label={`Preisverlauf: ${values.length} Messpunkte, min ${money(min)}, max ${money(max)}`}
    >
      <title>{`${values.length} Messpunkte · ${money(min)} – ${money(max)}`}</title>
      <polyline points={line} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={last[0]} cy={last[1]} r="2.6" fill="currentColor" />
    </svg>
  )
}

export function HistoryChart({ history, height = 180 }) {
  const points = (history || [])
    .map((point) => ({
      t: new Date(point.observed_at).getTime(),
      v: Number(point.landed_cost ?? point.price),
    }))
    .filter((point) => Number.isFinite(point.t) && Number.isFinite(point.v))
  if (points.length < 2) {
    return <div className="chart-empty">Noch zu wenig Messpunkte für ein Diagramm.</div>
  }
  const width = 620
  const pad = { left: 48, right: 14, top: 14, bottom: 24 }
  const values = points.map((p) => p.v)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const tMin = points[0].t
  const tMax = points[points.length - 1].t
  const tSpan = tMax - tMin || 1
  const xy = points.map((point) => [
    pad.left + ((point.t - tMin) / tSpan) * (width - pad.left - pad.right),
    pad.top + (1 - (point.v - min) / span) * (height - pad.top - pad.bottom),
  ])
  const line = xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const area = `${pad.left},${height - pad.bottom} ${line} ${width - pad.right},${height - pad.bottom}`
  const gridValues = [max, min + span / 2, min]
  const fmt = (ts) =>
    new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit' }).format(new Date(ts))
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="history-chart" role="img" aria-label="Landed-Cost-Verlauf">
      {gridValues.map((value, index) => {
        const y = pad.top + (index / (gridValues.length - 1)) * (height - pad.top - pad.bottom)
        return (
          <g key={index}>
            <line x1={pad.left} x2={width - pad.right} y1={y} y2={y} className="chart-grid" />
            <text x={pad.left - 8} y={y + 4} textAnchor="end" className="chart-label">
              {money(value, 0)}
            </text>
          </g>
        )
      })}
      <polygon points={area} className="chart-area" />
      <polyline points={line} className="chart-line" />
      {xy.map(([x, y], index) => (
        <circle key={index} cx={x} cy={y} r={points.length > 30 ? 1.6 : 2.6} className="chart-dot">
          <title>{`${money(values[index])} · ${fmt(points[index].t)}`}</title>
        </circle>
      ))}
      <text x={pad.left} y={height - 6} className="chart-label">
        {fmt(tMin)}
      </text>
      <text x={width - pad.right} y={height - 6} textAnchor="end" className="chart-label">
        {fmt(tMax)}
      </text>
    </svg>
  )
}
