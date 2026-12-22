export function money(value, digits = 2) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '–'
  return new Intl.NumberFormat('de-DE', {
    style: 'currency',
    currency: 'EUR',
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(number)
}

export function num(value) {
  if (value === '' || value === null || value === undefined) return null
  const parsed = Number(String(value).replace(',', '.'))
  return Number.isFinite(parsed) ? parsed : null
}

export function fmtDate(value, withTime = true) {
  if (!value) return '–'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return new Intl.DateTimeFormat('de-DE', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  }).format(date)
}

export function relativeTime(value) {
  if (!value) return '–'
  const timestamp = new Date(value).getTime()
  if (Number.isNaN(timestamp)) return '–'
  const diff = Date.now() - timestamp
  const minutes = Math.round(diff / 60000)
  if (Math.abs(minutes) < 1) return 'gerade eben'
  if (Math.abs(minutes) < 60) return `${minutes} Min.`
  const hours = Math.round(minutes / 60)
  if (Math.abs(hours) < 24) return `${hours} Std.`
  const days = Math.round(hours / 24)
  return `${days} Tg.`
}

export function categoryLabel(categories, code) {
  if (!code) return '–'
  const found = (categories || []).find((cat) => cat.code === code)
  return found ? found.label : code
}

export function warehouseLabel(value) {
  return String(value || 'CN').toUpperCase().startsWith('EU') ? 'EU-Lager' : 'China-Lager'
}

export function regimeText(calc) {
  if (!calc) return '–'
  if (calc.regime === 'high') return `Prozentualer Zoll (> ${money(calc.threshold, 0)})`
  if (calc.regime === 'low') return `Pauschal ${money(calc.fee_per_category, 0)} je Warenart`
  return 'EU-Lager – keine Einfuhrgebühren'
}

export function jobTypeLabel(type) {
  const labels = {
    watchlist: 'Watchlist prüfen',
    deal_scan: 'Deal-Suche',
    capture_refresh: 'Capture aktualisieren',
    maintenance: 'Wartung',
  }
  return labels[type] || type
}

export function scoreTone(score) {
  if (score >= 70) return 'good'
  if (score >= 45) return 'warn'
  return 'muted'
}

export function pct(value, digits = 1) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '–'
  return `${number.toFixed(digits).replace('.', ',')} %`
}

export function safeUrl(url) {
  if (!url) return null
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.toString() : null
  } catch {
    return null
  }
}
