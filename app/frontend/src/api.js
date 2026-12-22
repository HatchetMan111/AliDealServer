function getCookie(name) {
  const parts = document.cookie ? document.cookie.split('; ') : []
  for (const part of parts) {
    const index = part.indexOf('=')
    if (index === -1) continue
    if (part.slice(0, index) === name) return decodeURIComponent(part.slice(index + 1))
  }
  return ''
}

export function formatApiError(data, status) {
  if (!data) return `HTTP ${status}`
  if (typeof data === 'string') return data
  if (data.detail) {
    if (typeof data.detail === 'string') return data.detail
    if (Array.isArray(data.detail)) {
      return data.detail
        .map((entry) => {
          const loc = Array.isArray(entry.loc) ? entry.loc.filter((x) => x !== 'body').join('.') : ''
          return `${loc ? `${loc}: ` : ''}${entry.msg || 'ungültig'}`
        })
        .join('; ')
    }
  }
  if (data.error) return data.error
  return `HTTP ${status}`
}

export async function api(path, options = {}) {
  const { body, method = 'GET', headers = {}, ...rest } = options
  const finalHeaders = { Accept: 'application/json', ...headers }
  let payload = body
  if (body !== undefined && body !== null && !(body instanceof FormData)) {
    finalHeaders['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  if (method !== 'GET' && method !== 'HEAD') {
    const csrf = getCookie('alideals_csrf')
    if (csrf) finalHeaders['X-CSRF-Token'] = csrf
  }
  let response
  try {
    response = await fetch(path, {
      credentials: 'same-origin',
      method,
      headers: finalHeaders,
      body: payload,
      ...rest,
    })
  } catch (error) {
    const wrapped = new Error('Server nicht erreichbar')
    wrapped.cause = error
    throw wrapped
  }
  let data = null
  const text = await response.text()
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }
  if (response.status === 401) {
    window.dispatchEvent(new CustomEvent('alideals:unauthorized'))
  }
  if (!response.ok) {
    const error = new Error(formatApiError(data, response.status))
    error.status = response.status
    error.data = data
    throw error
  }
  return data
}

export function copyText(text) {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text)
  const area = document.createElement('textarea')
  area.value = text
  document.body.appendChild(area)
  area.select()
  document.execCommand('copy')
  document.body.removeChild(area)
  return Promise.resolve()
}
