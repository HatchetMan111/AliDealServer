import { useCallback, useEffect, useState } from 'react'
import { api, copyText } from '../api.js'
import { fmtDate, money } from '../utils.js'
import {
  Badge,
  ErrorBanner,
  IconAlert,
  IconCheck,
  IconCopy,
  IconDownload,
  IconExternal,
  IconPlus,
  IconRefresh,
  IconShield,
  IconTrash,
  LoadingBlock,
  Toggle,
  useToast,
} from '../components/ui.jsx'

const channelDefaults = {
  ntfy: { server: 'https://ntfy.sh', topic: '' },
  telegram: { bot_token: '', chat_id: '' },
  discord: { webhook_url: '' },
  webhook: { url: '', headers: '' },
}

export default function Settings({ onCategoriesChanged, onSettingsChanged }) {
  const toast = useToast()
  const [overview, setOverview] = useState(null)
  const [duty, setDuty] = useState(null)
  const [health, setHealth] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [apiForm, setApiForm] = useState({
    app_key: '',
    app_secret: '',
    access_token: '',
    tracking_id: '',
    region: 'de',
    api_base: '',
    sign_mode: 'hmac_sha256',
  })
  const [savingApi, setSavingApi] = useState(false)
  const [testingApi, setTestingApi] = useState(false)
  const [apiTest, setApiTest] = useState(null)
  const [channelForm, setChannelForm] = useState({ name: '', channel_type: 'ntfy', enabled: true, config: channelDefaults.ntfy })
  const [savingChannel, setSavingChannel] = useState(false)
  const [tokenName, setTokenName] = useState('Chrome-Erweiterung')
  const [newToken, setNewToken] = useState(null)
  const [catDrafts, setCatDrafts] = useState({})
  const [ruleDrafts, setRuleDrafts] = useState({})
  const [savingKey, setSavingKey] = useState('')

  const loadDuty = useCallback(async () => {
    const data = await api('/api/duty/categories')
    setDuty(data)
    setCatDrafts(
      Object.fromEntries(
        data.categories.map((cat) => [
          cat.code,
          {
            label: cat.label,
            keywords: cat.keywords || '',
            duty_rate: String(cat.duty_rate),
            vat_rate: String(cat.vat_rate),
          },
        ]),
      ),
    )
    setRuleDrafts(
      Object.fromEntries(
        data.rules.map((rule) => [
          rule.id,
          {
            threshold: String(rule.threshold),
            low_flat_duty_per_category: String(rule.low_flat_duty_per_category),
            low_handling_per_category: String(rule.low_handling_per_category),
            high_handling_per_category: String(rule.high_handling_per_category),
            vat_standard: String(rule.vat_standard),
            vat_reduced: String(rule.vat_reduced),
            ioss_threshold: String(rule.ioss_threshold),
            source_url: rule.source_url || '',
            notes: rule.notes || '',
          },
        ]),
      ),
    )
  }, [])

  const loadAll = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [settingsData, dutyData, healthData] = await Promise.all([
        api('/api/settings'),
        api('/api/duty/categories'),
        api('/health'),
      ])
      setOverview(settingsData)
      setDuty(dutyData)
      setHealth(healthData)
      setCatDrafts(
        Object.fromEntries(
          dutyData.categories.map((cat) => [
            cat.code,
            {
              label: cat.label,
              keywords: cat.keywords || '',
              duty_rate: String(cat.duty_rate),
              vat_rate: String(cat.vat_rate),
            },
          ]),
        ),
      )
      setRuleDrafts(
        Object.fromEntries(
          dutyData.rules.map((rule) => [
            rule.id,
            {
              threshold: String(rule.threshold),
              low_flat_duty_per_category: String(rule.low_flat_duty_per_category),
              low_handling_per_category: String(rule.low_handling_per_category),
              high_handling_per_category: String(rule.high_handling_per_category),
              vat_standard: String(rule.vat_standard),
              vat_reduced: String(rule.vat_reduced),
              ioss_threshold: String(rule.ioss_threshold),
              source_url: rule.source_url || '',
              notes: rule.notes || '',
            },
          ]),
        ),
      )
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  async function saveApi(event) {
    event.preventDefault()
    setSavingApi(true)
    setApiTest(null)
    try {
      const body = {}
      for (const key of ['app_key', 'app_secret', 'access_token', 'tracking_id', 'region', 'api_base', 'sign_mode']) {
        if (apiForm[key].trim()) body[key] = apiForm[key].trim()
      }
      await api('/api/settings/api', { method: 'PUT', body })
      toast.push('API-Zugangsdaten gespeichert', 'ok')
      setApiForm({ ...apiForm, app_key: '', app_secret: '', access_token: '' })
      await loadAll()
      onSettingsChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingApi(false)
    }
  }

  async function clearApi() {
    if (!window.confirm('API-Zugangsdaten wirklich löschen?')) return
    try {
      await api('/api/settings/api', { method: 'PUT', body: { clear: true } })
      toast.push('API-Zugangsdaten gelöscht', 'ok')
      setApiTest(null)
      await loadAll()
      onSettingsChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function testApi() {
    setTestingApi(true)
    setApiTest(null)
    try {
      const result = await api('/api/settings/api/test', { method: 'POST' })
      setApiTest(result)
      toast.push(result.ok ? 'API-Verbindung erfolgreich' : result.error || 'API-Test fehlgeschlagen', result.ok ? 'ok' : 'error')
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setTestingApi(false)
    }
  }

  function changeChannelType(type) {
    setChannelForm({ ...channelForm, channel_type: type, config: channelDefaults[type] })
  }

  async function createChannel(event) {
    event.preventDefault()
    setSavingChannel(true)
    try {
      let config
      if (channelForm.channel_type === 'ntfy') {
        config = { server: channelForm.config.server.trim() || 'https://ntfy.sh', topic: channelForm.config.topic.trim() }
      } else if (channelForm.channel_type === 'telegram') {
        config = { bot_token: channelForm.config.bot_token.trim(), chat_id: channelForm.config.chat_id.trim() }
      } else if (channelForm.channel_type === 'discord') {
        config = { webhook_url: channelForm.config.webhook_url.trim() }
      } else {
        config = { url: channelForm.config.url.trim(), headers: {} }
        if (channelForm.config.headers.trim()) {
          try {
            config.headers = JSON.parse(channelForm.config.headers)
          } catch {
            throw new Error('Headers müssen gültiges JSON sein (z. B. {"X-Key":"abc"}).')
          }
        }
      }
      await api('/api/settings/channels', {
        method: 'POST',
        body: { name: channelForm.name.trim(), channel_type: channelForm.channel_type, config, enabled: channelForm.enabled },
      })
      toast.push('Kanal angelegt', 'ok')
      setChannelForm({ name: '', channel_type: 'ntfy', enabled: true, config: channelDefaults.ntfy })
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingChannel(false)
    }
  }

  function updateChannelConfig(key, value) {
    setChannelForm({ ...channelForm, config: { ...channelForm.config, [key]: value } })
  }

  async function toggleChannel(channel, enabled) {
    try {
      await api(`/api/settings/channels/${channel.id}`, { method: 'PATCH', body: { enabled } })
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function testChannel(channel) {
    try {
      const result = await api(`/api/settings/channels/${channel.id}/test`, { method: 'POST' })
      toast.push(result.ok ? `Test an ${channel.name} gesendet` : result.error || result.message || 'Test fehlgeschlagen', result.ok ? 'ok' : 'error')
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function deleteChannel(channel) {
    if (!window.confirm(`Kanal „${channel.name}“ löschen?`)) return
    try {
      await api(`/api/settings/channels/${channel.id}`, { method: 'DELETE' })
      toast.push('Kanal gelöscht', 'ok')
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function createToken(event) {
    event.preventDefault()
    try {
      const result = await api('/api/settings/capture-tokens', { method: 'POST', body: { name: tokenName.trim() || 'Chrome-Erweiterung' } })
      setNewToken(result)
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function revokeToken(token) {
    if (!window.confirm(`Token „${token.name}“ widerrufen?`)) return
    try {
      await api(`/api/settings/capture-tokens/${token.id}`, { method: 'DELETE' })
      toast.push('Token widerrufen', 'ok')
      await loadAll()
    } catch (err) {
      toast.push(err.message, 'error')
    }
  }

  async function saveCategory(code) {
    const draft = catDrafts[code]
    setSavingKey(`cat-${code}`)
    try {
      await api(`/api/duty/categories/${code}`, {
        method: 'PATCH',
        body: {
          label: draft.label,
          keywords: draft.keywords,
          duty_rate: Number(String(draft.duty_rate).replace(',', '.')),
          vat_rate: Number(String(draft.vat_rate).replace(',', '.')),
        },
      })
      toast.push('Warenart gespeichert', 'ok')
      await loadDuty()
      onCategoriesChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingKey('')
    }
  }

  async function saveRule(ruleId) {
    const draft = ruleDrafts[ruleId]
    setSavingKey(`rule-${ruleId}`)
    try {
      const body = { source_url: draft.source_url, notes: draft.notes }
      for (const key of [
        'threshold',
        'low_flat_duty_per_category',
        'low_handling_per_category',
        'high_handling_per_category',
        'vat_standard',
        'vat_reduced',
        'ioss_threshold',
      ]) {
        const value = Number(String(draft[key]).replace(',', '.'))
        if (!Number.isFinite(value)) throw new Error('Ungültige Zahl in der Zollregel')
        body[key] = value
      }
      await api(`/api/duty/rules/${ruleId}`, { method: 'PATCH', body })
      toast.push('Zollregel gespeichert', 'ok')
      await loadDuty()
      onCategoriesChanged?.()
    } catch (err) {
      toast.push(err.message, 'error')
    } finally {
      setSavingKey('')
    }
  }

  if (loading && !overview) {
    return <div className="page"><LoadingBlock label="Lade Einstellungen …" /></div>
  }

  const apiInfo = overview?.api

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Einstellungen</h1>
          <p className="muted">API-Zugang, Benachrichtigungen, Browser-Erweiterung und Zollregeln.</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={loadAll}>
          <IconRefresh size={16} /> Aktualisieren
        </button>
      </div>

      <ErrorBanner message={error} onRetry={loadAll} />

      <div className="settings-grid">
        <section className="settings-card">
          <div className="section-heading">
            <h2>AliExpress-API</h2>
            <Badge tone={apiInfo?.configured ? 'good' : 'warn'}>{apiInfo?.configured ? 'konfiguriert' : 'nicht konfiguriert'}</Badge>
          </div>
          <p className="muted small">
            Offizielle Affiliate-/Open-Platform-API. Zugang muss bei AliExpress beantragt werden; der Installer kann ihn nicht
            beschaffen. Ohne API funktionieren Capture und manuelle Erfassung, aber keine automatischen Suchen.
          </p>
          {apiInfo?.configured && (
            <div className="api-summary">
              <span>App-Key: <code>{apiInfo.app_key}</code></span>
              <span>Tracking-ID: <code>{apiInfo.tracking_id || '–'}</code></span>
              <span>Token: {apiInfo.has_access_token ? 'gespeichert' : 'kein Access-Token'}</span>
              <span>Region: {apiInfo.region}</span>
            </div>
          )}
          <form className="form-stack" onSubmit={saveApi}>
            <div className="form-grid two">
              <label>
                App-Key {apiInfo?.configured ? '(leer = behalten)' : ''}
                <input type="text" value={apiForm.app_key} onChange={(e) => setApiForm({ ...apiForm, app_key: e.target.value })} autoComplete="off" />
              </label>
              <label>
                App-Secret {apiInfo?.configured ? '(leer = behalten)' : ''}
                <input type="password" value={apiForm.app_secret} onChange={(e) => setApiForm({ ...apiForm, app_secret: e.target.value })} autoComplete="new-password" />
              </label>
              <label>
                Access-Token (optional, leer = behalten)
                <input type="password" value={apiForm.access_token} onChange={(e) => setApiForm({ ...apiForm, access_token: e.target.value })} autoComplete="new-password" />
              </label>
              <label>
                Tracking-ID
                <input type="text" placeholder={apiInfo?.tracking_id || 'alideals'} value={apiForm.tracking_id} onChange={(e) => setApiForm({ ...apiForm, tracking_id: e.target.value })} />
              </label>
              <label>
                Region
                <input type="text" placeholder={apiInfo?.region || 'de'} value={apiForm.region} onChange={(e) => setApiForm({ ...apiForm, region: e.target.value })} />
              </label>
              <label>
                Signaturmodus
                <select value={apiForm.sign_mode} onChange={(e) => setApiForm({ ...apiForm, sign_mode: e.target.value })}>
                  <option value="hmac_sha256">HMAC-SHA256 (Standard)</option>
                  <option value="hmac_sha256_method">HMAC-SHA256 inkl. Methodenname</option>
                  <option value="hmac_sha256_amp">HMAC-SHA256 mit Secret + &amp;</option>
                  <option value="md5">MD5 (älter)</option>
                </select>
              </label>
              <label className="span-2">
                API-Basis-URL (nur bei abweichendem Gateway ändern)
                <input type="text" placeholder={apiInfo?.api_base || 'https://api-sg.aliexpress.com/sync'} value={apiForm.api_base} onChange={(e) => setApiForm({ ...apiForm, api_base: e.target.value })} />
              </label>
            </div>
            <div className="button-row">
              <button type="submit" className="btn btn-primary" disabled={savingApi}>
                {savingApi ? 'Speichert …' : 'API-Zugang speichern'}
              </button>
              <button type="button" className="btn btn-secondary" onClick={testApi} disabled={!apiInfo?.configured || testingApi}>
                {testingApi ? 'Teste …' : 'Verbindung testen'}
              </button>
              {apiInfo?.configured && (
                <button type="button" className="btn btn-danger-ghost" onClick={clearApi}>Zugangsdaten löschen</button>
              )}
            </div>
            {apiTest && (
              <div className={`inline-result ${apiTest.ok ? 'ok' : 'error'}`}>
                {apiTest.ok
                  ? `Verbindung ok – Beispiel: ${apiTest.sample_title || 'keine Treffer'}`
                  : apiTest.error || 'Test fehlgeschlagen'}
              </div>
            )}
          </form>
        </section>

        <section className="settings-card">
          <div className="section-heading">
            <h2>Browser-Erweiterung</h2>
            <a className="btn btn-secondary btn-sm" href="/api/extension.zip" download>
              <IconDownload size={15} /> extension.zip
            </a>
          </div>
          <p className="muted small">
            Die Chrome-Erweiterung (MV3) liest nur nach Klick auf „Produkt erfassen“ die aktuelle AliExpress-Seite aus.
            Keine Cookies, kein Hintergrund-Scan.
          </p>
          <ol className="step-list">
            <li>ZIP herunterladen und entpacken.</li>
            <li>In Chrome <code>chrome://extensions</code> öffnen → Entwicklermodus aktivieren → „Entpackte Erweiterung laden“ → Ordner wählen.</li>
            <li>Unten einen Capture-Token erzeugen und zusammen mit der Backend-URL in der Erweiterung eintragen.</li>
          </ol>
          {!overview?.extension_available && (
            <div className="info-banner">
              <IconAlert size={15} />
              <span>
                Die Erweiterung wurde auf diesem Server nicht gefunden. Der Installer legt sie unter <code>/opt/alideals/extension</code> ab.
              </span>
            </div>
          )}
          <form className="inline-form" onSubmit={createToken}>
            <input type="text" value={tokenName} onChange={(e) => setTokenName(e.target.value)} placeholder="Name des Tokens" />
            <button type="submit" className="btn btn-primary btn-sm"><IconPlus size={15} /> Token erzeugen</button>
          </form>
          {newToken && (
            <div className="token-reveal">
              <div className="token-head">
                <strong>Neuer Capture-Token – nur jetzt sichtbar</strong>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => copyText(newToken.token).then(() => toast.push('Token kopiert', 'ok'))}>
                  <IconCopy size={15} /> Kopieren
                </button>
              </div>
              <code className="token-code">{newToken.token}</code>
              <small className="muted">{newToken.hint}</small>
            </div>
          )}
          <div className="token-list">
            {(overview?.capture_tokens || []).map((token) => (
              <div key={token.id} className={`token-row ${token.revoked_at ? 'is-revoked' : ''}`}>
                <div>
                  <strong>{token.name}</strong>
                  <span className="muted small">
                    <code>{token.prefix}…</code> · erstellt {fmtDate(token.created_at)} · zuletzt benutzt {token.last_used_at ? fmtDate(token.last_used_at) : 'nie'}
                  </span>
                </div>
                {token.revoked_at ? (
                  <Badge tone="muted">widerrufen</Badge>
                ) : (
                  <button type="button" className="btn btn-danger-ghost btn-sm" onClick={() => revokeToken(token)}>Widerrufen</button>
                )}
              </div>
            ))}
          </div>
        </section>

        <section className="settings-card">
          <div className="section-heading">
            <h2>Benachrichtigungen</h2>
            <Badge tone="muted">{(overview?.channels || []).length} Kanäle</Badge>
          </div>
          <div className="channel-list">
            {(overview?.channels || []).length === 0 && <p className="muted small">Noch keine Kanäle. Alarme erscheinen weiterhin in der Glocke.</p>}
            {(overview?.channels || []).map((channel) => (
              <div className="channel-row" key={channel.id}>
                <div>
                  <strong>{channel.name}</strong>
                  <span className="muted small"> · {channel.channel_type}</span>
                </div>
                <div className="button-row">
                  <Toggle checked={channel.enabled} onChange={(value) => toggleChannel(channel, value)} label="Kanal aktiv" />
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => testChannel(channel)}>Test</button>
                  <button type="button" className="icon-btn danger" onClick={() => deleteChannel(channel)} aria-label="Kanal löschen">
                    <IconTrash size={16} />
                  </button>
                </div>
              </div>
            ))}
          </div>
          <form className="form-stack" onSubmit={createChannel}>
            <div className="form-grid two">
              <label>
                Name
                <input type="text" required value={channelForm.name} onChange={(e) => setChannelForm({ ...channelForm, name: e.target.value })} placeholder="z. B. Telefon" />
              </label>
              <label>
                Typ
                <select value={channelForm.channel_type} onChange={(e) => changeChannelType(e.target.value)}>
                  <option value="ntfy">ntfy</option>
                  <option value="telegram">Telegram</option>
                  <option value="discord">Discord</option>
                  <option value="webhook">Webhook</option>
                </select>
              </label>
            </div>
            {channelForm.channel_type === 'ntfy' && (
              <div className="form-grid two">
                <label>
                  ntfy-Server
                  <input type="url" value={channelForm.config.server} onChange={(e) => updateChannelConfig('server', e.target.value)} />
                </label>
                <label>
                  Topic
                  <input type="text" required value={channelForm.config.topic} onChange={(e) => updateChannelConfig('topic', e.target.value)} />
                </label>
              </div>
            )}
            {channelForm.channel_type === 'telegram' && (
              <div className="form-grid two">
                <label>
                  Bot-Token
                  <input type="password" required value={channelForm.config.bot_token} onChange={(e) => updateChannelConfig('bot_token', e.target.value)} autoComplete="off" />
                </label>
                <label>
                  Chat-ID
                  <input type="text" required value={channelForm.config.chat_id} onChange={(e) => updateChannelConfig('chat_id', e.target.value)} />
                </label>
              </div>
            )}
            {channelForm.channel_type === 'discord' && (
              <label>
                Discord-Webhook-URL
                <input type="url" required value={channelForm.config.webhook_url} onChange={(e) => updateChannelConfig('webhook_url', e.target.value)} />
              </label>
            )}
            {channelForm.channel_type === 'webhook' && (
              <>
                <label>
                  Webhook-URL
                  <input type="url" required value={channelForm.config.url} onChange={(e) => updateChannelConfig('url', e.target.value)} />
                </label>
                <label>
                  Zusätzliche Header (JSON, optional)
                  <input type="text" placeholder='{"Authorization":"Bearer …"}' value={channelForm.config.headers} onChange={(e) => updateChannelConfig('headers', e.target.value)} />
                </label>
              </>
            )}
            <button type="submit" className="btn btn-secondary" disabled={savingChannel}>
              {savingChannel ? 'Speichert …' : 'Kanal hinzufügen'}
            </button>
          </form>
        </section>

        <section className="settings-card settings-wide">
          <div className="section-heading">
            <h2><IconShield size={20} /> Zollprofil Deutschland</h2>
            <button type="button" className="btn btn-ghost btn-sm" onClick={loadDuty}><IconRefresh size={15} /> Neu laden</button>
          </div>
          <div className="disclaimer-box">
            <IconAlert size={16} />
            <span>
              Schätzwerte, keine verbindliche Zoll-/Steuerauskunft. Warenarten und Zollsätze sind Richtwerte und hier editierbar.
              Maßgeblich sind HS-Code, Ursprungsland und die aktuellen Vorgaben der Zollbehörde.
            </span>
          </div>
          {duty && (
            <>
              <h3>Warenarten & Schätzsätze</h3>
              <div className="table-wrap">
                <table className="data-table duty-table">
                  <thead>
                    <tr>
                      <th>Code</th>
                      <th>Bezeichnung</th>
                      <th>Zollsatz &gt; Schwelle (%)</th>
                      <th>MwSt. (%)</th>
                      <th>Stichwörter</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {duty.categories.map((cat) => {
                      const draft = catDrafts[cat.code] || { label: cat.label, keywords: cat.keywords, duty_rate: String(cat.duty_rate), vat_rate: String(cat.vat_rate) }
                      return (
                        <tr key={cat.code}>
                          <td><code>{cat.code}</code></td>
                          <td>
                            <input type="text" value={draft.label} onChange={(e) => setCatDrafts({ ...catDrafts, [cat.code]: { ...draft, label: e.target.value } })} />
                          </td>
                          <td>
                            <input type="number" min="0" max="100" step="0.1" value={draft.duty_rate} onChange={(e) => setCatDrafts({ ...catDrafts, [cat.code]: { ...draft, duty_rate: e.target.value } })} />
                          </td>
                          <td>
                            <input type="number" min="0" max="100" step="0.1" value={draft.vat_rate} onChange={(e) => setCatDrafts({ ...catDrafts, [cat.code]: { ...draft, vat_rate: e.target.value } })} />
                          </td>
                          <td>
                            <input type="text" value={draft.keywords} onChange={(e) => setCatDrafts({ ...catDrafts, [cat.code]: { ...draft, keywords: e.target.value } })} />
                          </td>
                          <td>
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => saveCategory(cat.code)} disabled={savingKey === `cat-${cat.code}`}>
                              {savingKey === `cat-${cat.code}` ? '…' : 'Speichern'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              <h3>Zeitliche Zollregeln</h3>
              <div className="rule-editor-list">
                {duty.rules.map((rule) => {
                  const draft = ruleDrafts[rule.id] || {}
                  const setDraft = (key, value) => setRuleDrafts({ ...ruleDrafts, [rule.id]: { ...draft, [key]: value } })
                  return (
                    <div className="rule-editor" key={rule.id}>
                      <div className="rule-editor-head">
                        <div>
                          <strong>{rule.name}</strong>
                          <span className="muted small">gültig {fmtDate(rule.valid_from, false)} – {rule.valid_to ? fmtDate(rule.valid_to, false) : 'offen'}</span>
                        </div>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => saveRule(rule.id)} disabled={savingKey === `rule-${rule.id}`}>
                          {savingKey === `rule-${rule.id}` ? '…' : 'Regel speichern'}
                        </button>
                      </div>
                      <div className="rule-fields">
                        <label>Schwelle (€)<input type="number" min="0" step="0.01" value={draft.threshold ?? ''} onChange={(e) => setDraft('threshold', e.target.value)} /></label>
                        <label>Pauschalzoll je Warenart (€)<input type="number" min="0" step="0.01" value={draft.low_flat_duty_per_category ?? ''} onChange={(e) => setDraft('low_flat_duty_per_category', e.target.value)} /></label>
                        <label>Bearbeitung unter Schwelle (€)<input type="number" min="0" step="0.01" value={draft.low_handling_per_category ?? ''} onChange={(e) => setDraft('low_handling_per_category', e.target.value)} /></label>
                        <label>Bearbeitung über Schwelle (€)<input type="number" min="0" step="0.01" value={draft.high_handling_per_category ?? ''} onChange={(e) => setDraft('high_handling_per_category', e.target.value)} /></label>
                        <label>MwSt. Standard (%)<input type="number" min="0" step="0.1" value={draft.vat_standard ?? ''} onChange={(e) => setDraft('vat_standard', e.target.value)} /></label>
                        <label>MwSt. ermäßigt (%)<input type="number" min="0" step="0.1" value={draft.vat_reduced ?? ''} onChange={(e) => setDraft('vat_reduced', e.target.value)} /></label>
                        <label>IOSS-Schwelle (€)<input type="number" min="0" step="0.01" value={draft.ioss_threshold ?? ''} onChange={(e) => setDraft('ioss_threshold', e.target.value)} /></label>
                        <label>Quellen-URL<input type="url" value={draft.source_url ?? ''} onChange={(e) => setDraft('source_url', e.target.value)} /></label>
                      </div>
                      <label>
                        Notiz
                        <input type="text" value={draft.notes ?? ''} onChange={(e) => setDraft('notes', e.target.value)} />
                      </label>
                      {rule.source_url && (
                        <a className="small" href={rule.source_url} target="_blank" rel="noreferrer noopener">
                          <IconExternal size={13} /> Quelle öffnen
                        </a>
                      )}
                    </div>
                  )
                })}
              </div>
            </>
          )}
        </section>
      </div>

      <footer className="settings-footer muted small">
        AliDeals {health?.version || ''} · Single-Admin, Daten bleiben in dieser LXC ·{' '}
        {health?.time ? `Serverzeit ${fmtDate(health.time)}` : ''}
      </footer>
    </div>
  )
}
