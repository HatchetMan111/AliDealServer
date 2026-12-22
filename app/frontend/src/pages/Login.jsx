import { useState } from 'react'
import { api } from '../api.js'
import { IconArrow, IconShield, IconTrend, LogoMark } from '../components/ui.jsx'

export default function Login({ onLogin }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await api('/api/auth/login', {
        method: 'POST',
        body: { username: username.trim(), password },
      })
      onLogin(result.username)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-screen">
      <div className="login-card">
        <div className="login-brand">
          <span className="brand-mark"><LogoMark size={34} /></span>
          <div>
            <h1>AliDeals</h1>
            <p>Dealradar & Zoll-Optimierer</p>
          </div>
        </div>
        <div className="login-features">
          <div><IconTrend size={18} /><span>Gleiches Produkt günstiger finden – inkl. Landed Cost</span></div>
          <div><IconShield size={18} /><span>Zoll und Gebühren je Warenart clever bündeln</span></div>
          <div><IconArrow size={18} /><span>Cron-Jobs, Watchlist und Preisalarme</span></div>
        </div>
        <form className="form-stack" onSubmit={submit}>
          {error && <div className="error-banner" role="alert">{error}</div>}
          <label>
            Benutzername
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            Passwort
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
              autoFocus
            />
          </label>
          <button type="submit" className="btn btn-primary btn-lg" disabled={busy}>
            {busy ? 'Anmeldung läuft …' : 'Anmelden'}
          </button>
        </form>
        <p className="login-hint">
          Zugangsdaten stehen in der Installer-Ausgabe. Alles läuft lokal in deinem LXC.
        </p>
      </div>
    </div>
  )
}
