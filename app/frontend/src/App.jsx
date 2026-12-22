import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from './api.js'
import { fmtDate } from './utils.js'
import {
  Badge,
  IconBell,
  IconCart,
  IconCheck,
  IconClock,
  IconEye,
  IconGrid,
  IconLogout,
  IconMoon,
  IconSettings,
  IconSun,
  LogoMark,
  Spinner,
  useToast,
} from './components/ui.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Jobs from './pages/Jobs.jsx'
import Login from './pages/Login.jsx'
import Optimizer from './pages/Optimizer.jsx'
import Settings from './pages/Settings.jsx'
import Watchlist from './pages/Watchlist.jsx'

const NAV = [
  { key: 'dashboard', label: 'Dealradar', icon: IconGrid },
  { key: 'watchlist', label: 'Watchlist', icon: IconEye },
  { key: 'optimizer', label: 'Zoll-Optimierer', icon: IconCart },
  { key: 'jobs', label: 'Cron-Jobs', icon: IconClock },
  { key: 'settings', label: 'Einstellungen', icon: IconSettings },
]

function pageFromHash() {
  const raw = window.location.hash.replace(/^#\/?/, '')
  return NAV.some((item) => item.key === raw) ? raw : 'dashboard'
}

export default function App() {
  const toast = useToast()
  const [booting, setBooting] = useState(true)
  const [user, setUser] = useState(null)
  const [page, setPage] = useState(pageFromHash)
  const [categories, setCategories] = useState([])
  const [alerts, setAlerts] = useState([])
  const [alertOpen, setAlertOpen] = useState(false)
  const [theme, setTheme] = useState(() => window.localStorage.getItem('alideals.theme') || 'dark')

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    window.localStorage.setItem('alideals.theme', theme)
  }, [theme])

  useEffect(() => {
    const onHash = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    const onUnauthorized = () => {
      setUser(null)
      setAlerts([])
      setAlertOpen(false)
    }
    window.addEventListener('alideals:unauthorized', onUnauthorized)
    return () => window.removeEventListener('alideals:unauthorized', onUnauthorized)
  }, [])

  const loadCategories = useCallback(async () => {
    try {
      const data = await api('/api/duty/categories')
      setCategories(data.categories || [])
    } catch {
      /* Seiten zeigen eigene Fehler */
    }
  }, [])

  const loadAlerts = useCallback(async () => {
    try {
      const data = await api('/api/alerts?limit=25')
      setAlerts(data.items || [])
    } catch {
      /* still */
    }
  }, [])

  useEffect(() => {
    let active = true
    api('/api/auth/me')
      .then((result) => {
        if (!active) return
        if (result.authenticated) {
          setUser(result.username)
          loadCategories()
          loadAlerts()
        }
      })
      .catch(() => {})
      .finally(() => active && setBooting(false))
    return () => {
      active = false
    }
  }, [loadAlerts, loadCategories])

  useEffect(() => {
    if (!user) return undefined
    const timer = window.setInterval(loadAlerts, 30000)
    return () => window.clearInterval(timer)
  }, [user, loadAlerts])

  function navigate(key) {
    window.location.hash = `#/${key}`
    setPage(key)
    setAlertOpen(false)
  }

  function handleLogin(username) {
    setUser(username)
    loadCategories()
    loadAlerts()
    navigate('dashboard')
  }

  async function logout() {
    try {
      await api('/api/auth/logout', { method: 'POST' })
    } catch {
      /* Cookies werden lokal trotzdem verworfen */
    }
    setUser(null)
    setAlerts([])
    setAlertOpen(false)
  }

  async function markAlertRead(alert) {
    if (alert.read) return
    try {
      await api(`/api/alerts/${alert.id}/read`, { method: 'POST' })
      setAlerts((current) => current.map((entry) => (entry.id === alert.id ? { ...entry, read: 1 } : entry)))
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function markAllRead() {
    try {
      await api('/api/alerts/read-all', { method: 'POST' })
      setAlerts((current) => current.map((entry) => ({ ...entry, read: 1 })))
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  const unread = useMemo(() => alerts.filter((alert) => !alert.read).length, [alerts])

  if (booting) {
    return (
      <div className="boot-screen">
        <LogoMark size={42} />
        <Spinner />
        <span>AliDeals startet …</span>
      </div>
    )
  }

  if (!user) return <Login onLogin={handleLogin} />

  const current = NAV.find((item) => item.key === page) || NAV[0]

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button type="button" className="brand" onClick={() => navigate('dashboard')}>
          <span className="brand-mark"><LogoMark size={28} /></span>
          <span>
            <strong>AliDeals</strong>
            <small>Dealradar &amp; Zoll</small>
          </span>
        </button>
        <nav className="side-nav" aria-label="Hauptnavigation">
          {NAV.map((item) => {
            const Icon = item.icon
            return (
              <button
                key={item.key}
                type="button"
                className={`nav-item ${page === item.key ? 'is-active' : ''}`}
                onClick={() => navigate(item.key)}
              >
                <Icon size={19} />
                <span>{item.label}</span>
              </button>
            )
          })}
        </nav>
        <div className="sidebar-foot">
          <span className="muted small">Single-Admin · lokal</span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={logout}>
            <IconLogout size={16} /> Abmelden
          </button>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-title">
            <span className="topbar-brand"><LogoMark size={24} /> AliDeals</span>
            <h2>{current.label}</h2>
          </div>
          <div className="topbar-actions">
            <button
              type="button"
              className="icon-btn theme-toggle"
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
              aria-label="Farbschema umschalten"
              title="Hell/Dunkel"
            >
              {theme === 'dark' ? <IconSun size={18} /> : <IconMoon size={18} />}
            </button>
            <div className="alert-anchor">
              <button
                type="button"
                className="icon-btn bell-btn"
                onClick={() => setAlertOpen((open) => !open)}
                aria-label={`Alarme (${unread} ungelesen)`}
              >
                <IconBell size={19} />
                {unread > 0 && <span className="bell-count">{unread > 9 ? '9+' : unread}</span>}
              </button>
              {alertOpen && (
                <div className="alert-popover">
                  <div className="alert-popover-head">
                    <strong>Alarme</strong>
                    {unread > 0 && (
                      <button type="button" className="btn btn-ghost btn-sm" onClick={markAllRead}>Alle gelesen</button>
                    )}
                  </div>
                  {alerts.length === 0 ? (
                    <p className="muted small popover-empty">Noch keine Alarme.</p>
                  ) : (
                    <div className="popover-list">
                      {alerts.map((alert) => (
                        <button
                          type="button"
                          key={alert.id}
                          className={`popover-alert ${alert.read ? 'is-read' : ''}`}
                          onClick={() => markAlertRead(alert)}
                        >
                          <span className="popover-alert-top">
                            <Badge tone={alert.alert_type === 'watch' ? 'warn' : 'good'}>{alert.alert_type}</Badge>
                            <span className="muted small">{fmtDate(alert.created_at)}</span>
                            {!alert.read && <IconCheck size={14} />}
                          </span>
                          <strong>{alert.title}</strong>
                          <span className="popover-body">{alert.body}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            <span className="user-pill" title="Angemeldet als">{user}</span>
          </div>
        </header>

        <main className="content">
          {page === 'dashboard' && (
            <Dashboard
              categories={categories}
              onOpenSettings={() => navigate('settings')}
              onGoBasket={() => navigate('optimizer')}
            />
          )}
          {page === 'watchlist' && <Watchlist categories={categories} onChanged={loadAlerts} />}
          {page === 'optimizer' && (
            <Optimizer categories={categories} onOpenSettings={() => navigate('settings')} />
          )}
          {page === 'jobs' && (
            <Jobs categories={categories} onOpenSettings={() => navigate('settings')} />
          )}
          {page === 'settings' && (
            <Settings
              onCategoriesChanged={loadCategories}
              onSettingsChanged={loadAlerts}
            />
          )}
        </main>
      </div>

      <nav className="mobile-nav" aria-label="Mobile Navigation">
        {NAV.map((item) => {
          const Icon = item.icon
          return (
            <button
              key={item.key}
              type="button"
              className={page === item.key ? 'is-active' : ''}
              onClick={() => navigate(item.key)}
            >
              <Icon size={20} />
              <span>{item.label.split(' ')[0]}</span>
            </button>
          )
        })}
      </nav>
    </div>
  )
}
