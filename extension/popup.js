const $ = (id) => document.getElementById(id);

const state = {
  backendUrl: '',
  captureToken: '',
  tab: null,
  extracted: null,
  connected: false,
};

function showStatus(el, message, tone = 'info') {
  el.textContent = message;
  el.className = `status show ${tone}`;
}

function hideStatus(el) {
  el.className = 'status';
  el.textContent = '';
}

function normalizeBase(raw) {
  let value = String(raw || '').trim();
  if (!value) return '';
  if (!/^https?:\/\//i.test(value)) value = `http://${value}`;
  try {
    const url = new URL(value);
    if (!['http:', 'https:'].includes(url.protocol)) return '';
    return url.origin + url.pathname.replace(/\/+$/, '');
  } catch {
    return '';
  }
}

function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeHref(value) {
  try {
    const parsed = new URL(value);
    return ['http:', 'https:'].includes(parsed.protocol) ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function formatEuro(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '–';
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(number);
}

function updateBadge() {
  const badge = $('connectionBadge');
  badge.textContent = state.connected ? 'verbunden' : state.backendUrl && state.captureToken ? 'konfiguriert' : 'nicht verbunden';
  badge.style.color = state.connected ? '#36d399' : 'var(--muted)';
}

async function currentTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return tabs[0] || null;
}

async function requestBackendOrigin(base) {
  let origin;
  try {
    origin = new URL(base).origin + '/*';
  } catch {
    throw new Error('Ungültige Backend-URL');
  }
  const granted = await chrome.permissions.request({ origins: [origin] });
  if (!granted) throw new Error('Zugriff auf die Backend-URL wurde nicht erlaubt.');
}

async function apiFetch(path, options = {}) {
  const response = await fetch(`${state.backendUrl}${path}`, {
    ...options,
    headers: {
      Accept: 'application/json',
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      'X-Capture-Token': state.captureToken,
      ...(options.headers || {}),
    },
  });
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!response.ok) {
    const detail = data && typeof data === 'object' ? data.detail || data.error : data;
    const message = typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map((d) => d.msg || 'ungültig').join('; ') : `HTTP ${response.status}`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return data;
}

async function testConnection() {
  const statusEl = $('settingsStatus');
  try {
    if (!state.backendUrl) throw new Error('Bitte zuerst eine Backend-URL eintragen.');
    if (!state.captureToken) throw new Error('Bitte einen Capture-Token eintragen.');
    const result = await apiFetch('/api/v1/capture/status');
    state.connected = true;
    updateBadge();
    showStatus(statusEl, `Verbunden – Token „${result.token_name}“ ist gültig.`, 'ok');
    return true;
  } catch (error) {
    state.connected = false;
    updateBadge();
    showStatus(statusEl, error.message || 'Verbindung fehlgeschlagen', 'error');
    return false;
  }
}

async function saveSettings() {
  const statusEl = $('settingsStatus');
  const base = normalizeBase($('backendUrl').value);
  if (!base) {
    showStatus(statusEl, 'Bitte eine gültige http(s)-URL eintragen.', 'error');
    return;
  }
  try {
    await requestBackendOrigin(base);
  } catch (error) {
    showStatus(statusEl, error.message, 'error');
    return;
  }
  state.backendUrl = base;
  state.captureToken = $('captureToken').value.trim();
  $('backendUrl').value = base;
  await chrome.storage.local.set({ backendUrl: state.backendUrl, captureToken: state.captureToken });
  await testConnection();
}

async function forgetSettings() {
  state.backendUrl = '';
  state.captureToken = '';
  state.connected = false;
  $('backendUrl').value = '';
  $('captureToken').value = '';
  await chrome.storage.local.remove(['backendUrl', 'captureToken']);
  updateBadge();
  hideStatus($('settingsStatus'));
}

/**
 * Läuft in der AliExpress-Seite (isolated world). Liest DOM, JSON-LD und Text.
 * Gibt nur strukturierte Felder zurück – kein HTML, keine Cookies.
 */
function extractAliExpressProduct() {
  const clean = (value) => String(value || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const textOf = (el) => clean(el && (el.innerText || el.textContent));
  const warnings = [];
  const raw = {};

  function parsePrice(input) {
    const source = String(input || '').replace(/\u00a0/g, ' ');
    const match = source.match(/(\d{1,3}(?:[.\s]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)/);
    if (!match) return null;
    let num = match[1].replace(/\s/g, '');
    if (num.includes(',') && num.includes('.')) {
      num = num.lastIndexOf(',') > num.lastIndexOf('.') ? num.replace(/\./g, '').replace(',', '.') : num.replace(/,/g, '');
    } else if (num.includes(',')) {
      const parts = num.split(',');
      num = parts.length === 2 && parts[1].length <= 2 ? `${parts[0]}.${parts[1]}` : num.replace(/,/g, '');
    } else if (num.includes('.')) {
      const parts = num.split('.');
      if (parts.length > 2 || (parts.length === 2 && parts[1].length === 3)) num = num.replace(/\./g, '');
    }
    const value = Number.parseFloat(num);
    return Number.isFinite(value) ? Math.round(value * 100) / 100 : null;
  }

  const pageUrl = location.href.split('#')[0];
  let itemId = null;
  const urlMatch = pageUrl.match(/\/(?:item|i)\/(\d{6,})\.html/i);
  if (urlMatch) itemId = urlMatch[1];
  if (!itemId) {
    try {
      const productId = new URL(pageUrl).searchParams.get('productId');
      if (productId && /^\d{6,}$/.test(productId)) itemId = productId;
    } catch {
      /* ignore */
    }
  }

  // JSON-LD
  let ld = null;
  const findProduct = (node) => {
    if (!node || typeof node !== 'object') return null;
    if (Array.isArray(node)) {
      for (const child of node) {
        const found = findProduct(child);
        if (found) return found;
      }
      return null;
    }
    const types = Array.isArray(node['@type']) ? node['@type'] : [node['@type']];
    if (types.some((type) => String(type || '').toLowerCase() === 'product')) return node;
    if (node['@graph']) return findProduct(node['@graph']);
    return null;
  };
  for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const parsed = JSON.parse(script.textContent || 'null');
      const found = findProduct(parsed);
      if (found) {
        ld = found;
        break;
      }
    } catch {
      /* ungültiges JSON-LD ignorieren */
    }
  }

  const offersRaw = ld ? (Array.isArray(ld.offers) ? ld.offers[0] : ld.offers) : null;
  let jsonLdPrice = null;
  if (offersRaw && typeof offersRaw === 'object') {
    jsonLdPrice = parsePrice(offersRaw.price ?? offersRaw.lowPrice ?? offersRaw.highPrice);
  }
  let currency = String(offersRaw?.priceCurrency || '').toUpperCase();
  let title = clean(ld?.name) || '';
  if (!title) {
    const ogTitle = document.querySelector('meta[property="og:title"]')?.content;
    title = clean(ogTitle);
  }
  if (!title) {
    const h1 = document.querySelector('h1[data-pl="product-title"], h1');
    title = textOf(h1);
  }
  if (!title) title = clean(document.title.replace(/\s*[-–|]\s*(AliExpress|AliExpress\.com).*$/i, ''));
  if (!title) title = clean(document.title);

  let jsonLdImage = '';
  if (typeof ld?.image === 'string') jsonLdImage = ld.image;
  else if (Array.isArray(ld?.image)) jsonLdImage = typeof ld.image[0] === 'string' ? ld.image[0] : ld.image[0]?.url || '';
  else if (ld?.image && typeof ld.image === 'object') jsonLdImage = ld.image.url || '';
  const imageUrl = jsonLdImage || document.querySelector('meta[property="og:image"]')?.content || document.querySelector('img[class*="main-image"]')?.src || '';

  let brand = '';
  if (typeof ld?.brand === 'string') brand = clean(ld.brand);
  else if (ld?.brand && typeof ld.brand === 'object') brand = clean(ld.brand.name);

  // Preis: DOM-Kandidaten zuerst, dann JSON-LD
  let price = null;
  let priceText = '';
  const priceSelectors = [
    '[class*="price--currentPriceText"]',
    '[class*="currentPriceText"]',
    '[class*="Price--current"]',
    '[class*="product-price-current"]',
    '[class*="price-current"]',
    '[data-pl="product-price"]',
    '[class*="salePrice"]',
    '[class*="sale-price"]',
    '[class*="product-price"]',
  ];
  for (const selector of priceSelectors) {
    const el = document.querySelector(selector);
    if (!el) continue;
    const text = textOf(el);
    if (!text) continue;
    const parsed = parsePrice(text);
    if (parsed !== null && parsed > 0) {
      price = parsed;
      priceText = text;
      break;
    }
  }
  if (price === null && jsonLdPrice !== null && jsonLdPrice > 0) {
    price = jsonLdPrice;
    priceText = String(offersRaw?.price ?? offersRaw?.lowPrice ?? '');
  }
  if (!currency) {
    const hintText = `${priceText} ${document.body ? document.body.innerText.slice(0, 4000) : ''}`;
    if (/€|EUR/.test(hintText)) currency = 'EUR';
    else if (/\$|USD/.test(hintText)) currency = 'USD';
    else if (/£|GBP/.test(hintText)) currency = 'GBP';
  }
  if (!currency) currency = 'EUR';
  if (!priceText) {
    const metaPrice = document.querySelector('meta[property="product:price:amount"], meta[itemprop="price"]')?.content;
    if (metaPrice) {
      price = parsePrice(metaPrice);
      priceText = metaPrice;
    }
  }
  if (price === null) warnings.push('Kein Preis erkannt – bitte im Formular manuell eintragen.');

  let originalPrice = null;
  for (const selector of ['[class*="price--originalPrice"]', '[class*="originalPrice"]', 'del', 's[class*="price"]']) {
    const el = document.querySelector(selector);
    if (!el) continue;
    const parsed = parsePrice(textOf(el));
    if (parsed !== null && price !== null && parsed > price) {
      originalPrice = parsed;
      break;
    }
  }
  if (originalPrice === null && offersRaw) {
    const high = parsePrice(offersRaw.highPrice);
    if (high !== null && price !== null && high > price) originalPrice = high;
  }

  let seller = '';
  for (const selector of ['[class*="store-name"]', '[class*="shop-name"]', '[class*="seller-name"]', 'a[href*="/store/"] span']) {
    const el = document.querySelector(selector);
    const text = textOf(el);
    if (text && text.length <= 120) {
      seller = text;
      break;
    }
  }

  const bodyText = document.body ? document.body.innerText || '' : '';
  const lines = bodyText.split('\n').map(clean).filter(Boolean);

  // Versand
  const shippingLines = lines.filter((line) => /versand|shipping|lieferung|delivery|ships from/i.test(line)).slice(0, 8);
  raw.shipping_text = shippingLines.join(' | ').slice(0, 400);
  let shipping = 0;
  for (const line of shippingLines) {
    if (/kostenlos|free/i.test(line)) {
      shipping = 0;
      break;
    }
    const match = line.match(/(?:€|EUR)\s*(\d+[.,]\d{1,2})|(\d+[.,]\d{1,2})\s*€/i);
    if (match) {
      const parsed = parsePrice(match[0]);
      if (parsed !== null) {
        shipping = parsed;
        break;
      }
    }
  }

  // Coins
  const coinLines = lines.filter((line) => /\bcoins?\b|münzen|muenzen/i.test(line)).slice(0, 4);
  raw.coins_text = coinLines.join(' | ').slice(0, 300);
  let coinsDiscount = 0;
  let coinPercent = null;
  for (const line of coinLines) {
    const euro = line.match(/(?:€|EUR)\s*(\d+[.,]?\d*)|(\d+[.,]?\d*)\s*€/i);
    if (euro && price !== null) {
      const value = parsePrice(euro[0]);
      if (value !== null && value > 0 && value < price * 0.9) {
        coinsDiscount = value;
        break;
      }
    }
    const percent = line.match(/(\d+[.,]?\d*)\s*%/);
    if (percent && coinPercent === null) coinPercent = parsePrice(percent[1]);
  }
  if (!coinsDiscount && coinPercent && price !== null && coinPercent > 0 && coinPercent <= 50) {
    coinsDiscount = Math.round(price * coinPercent) / 100;
    warnings.push(`Coins-Rabatt aus ${coinPercent} % geschätzt – bitte prüfen.`);
  } else if (!coinsDiscount && coinLines.length) {
    warnings.push('Coins-Hinweis gefunden, aber kein Euro-Betrag erkannt – bitte prüfen.');
  }

  // Coupons
  const couponLines = lines.filter((line) => /coupon|gutschein/i.test(line) && /rabatt|discount|off|save|sparen|€|%/i.test(line)).slice(0, 4);
  raw.coupon_text = couponLines.join(' | ').slice(0, 300);
  let couponDiscount = 0;
  let couponPercent = null;
  for (const line of couponLines) {
    const euro = line.match(/(?:€|EUR)\s*(\d+[.,]?\d*)|(\d+[.,]?\d*)\s*€/i);
    if (euro && price !== null) {
      const value = parsePrice(euro[0]);
      if (value !== null && value > 0 && value < price * 0.9) {
        couponDiscount = value;
        break;
      }
    }
    const percent = line.match(/(\d+[.,]?\d*)\s*%/);
    if (percent && couponPercent === null) couponPercent = parsePrice(percent[1]);
  }
  if (!couponDiscount && couponPercent && price !== null && couponPercent > 0 && couponPercent <= 80) {
    couponDiscount = Math.round(price * couponPercent) / 100;
    warnings.push(`Coupon-Rabatt aus ${couponPercent} % geschätzt – bitte prüfen.`);
  } else if (!couponDiscount && couponLines.length) {
    warnings.push('Coupon-Hinweis gefunden, aber kein Euro-Betrag erkannt – bitte prüfen.');
  }

  // MwSt.
  const vatIncluded = /inkl\.?\s*(steuern|mwst|ust)|incl\.?\s*(taxes|vat)|tax(?:es)?\s+included|preis\s+inkl/i.test(bodyText);

  // Lager
  const originLines = lines.filter((line) => /ships? from|dispatched from|warehouse|versand aus|lager in|lieferung aus/i.test(line)).slice(0, 6);
  raw.origin_text = originLines.join(' | ').slice(0, 300);
  const euPattern = /(spain|spanien|poland|polen|czech|tschechien|france|frankreich|germany|deutschland|italy|italien|netherlands|niederlande|european warehouse|eu[- ]warehouse|\beu\b)/i;
  let warehouse = 'CN';
  if (originLines.some((line) => /versand aus|ships? from|warehouse|lager in|lieferung aus/i.test(line) && euPattern.test(line))) {
    warehouse = 'EU';
  }

  // Kategorie aus Breadcrumbs
  let aliCategory = '';
  const crumbs = Array.from(document.querySelectorAll('[class*="breadcrumb"] a, [class*="Breadcrumb"] a'))
    .map((el) => textOf(el))
    .filter(Boolean);
  if (crumbs.length) aliCategory = crumbs.slice(-2).join(' > ').slice(0, 200);

  if (!itemId) {
    warnings.push('Keine AliExpress-Item-ID erkannt. Bitte eine Produktseite (…/item/…html) öffnen.');
  }
  if (currency && currency !== 'EUR') {
    warnings.push(`Preis scheint in ${currency} angegeben zu sein. Bitte im AliExpress-Shop auf EUR umstellen und den Preis in Euro eintragen.`);
  }

  raw.page_title = document.title;
  raw.currency = currency;
  raw.price_text = priceText.slice(0, 120);
  raw.vat_included_detected = vatIncluded;
  raw.coin_percent = coinPercent;
  raw.coupon_percent = couponPercent;

  return {
    url: pageUrl,
    item_id: itemId,
    title,
    price,
    original_price: originalPrice,
    currency: currency || 'EUR',
    shipping,
    coins_discount: coinsDiscount,
    coupon_discount: couponDiscount,
    vat_included: vatIncluded,
    warehouse,
    seller,
    image_url: imageUrl,
    brand,
    ali_category: aliCategory,
    hints: warnings,
    raw,
  };
}

function fillPreview(data) {
  state.extracted = data;
  const warningsEl = $('warnings');
  warningsEl.innerHTML = '';
  for (const hint of data.hints || []) {
    const div = document.createElement('div');
    div.className = 'warning';
    div.textContent = hint;
    warningsEl.appendChild(div);
  }
  $('fUrl').value = data.url || '';
  $('fTitle').value = data.title || '';
  $('fPrice').value = data.price ?? '';
  $('fShipping').value = data.shipping ?? 0;
  $('fCoins').value = data.coins_discount ?? 0;
  $('fCoupon').value = data.coupon_discount ?? 0;
  $('fOriginal').value = data.original_price ?? '';
  $('fSeller').value = data.seller || '';
  $('fCategory').value = '';
  $('fWarehouse').value = data.warehouse === 'EU' ? 'EU' : 'CN';
  $('fVat').checked = Boolean(data.vat_included);
  $('previewForm').classList.remove('hidden');
  $('result').classList.add('hidden');
  $('result').innerHTML = '';
}

async function scanPage() {
  const scanStatus = $('scanStatus');
  hideStatus(scanStatus);
  if (!state.tab) state.tab = await currentTab();
  if (!state.tab || !state.tab.id) {
    showStatus(scanStatus, 'Kein aktiver Tab gefunden.', 'error');
    return;
  }
  if (!/^https?:/i.test(state.tab.url || '')) {
    showStatus(scanStatus, 'Diese Seite kann nicht ausgelesen werden. Bitte eine AliExpress-Produktseite öffnen.', 'error');
    return;
  }
  try {
    const injection = await chrome.scripting.executeScript({
      target: { tabId: state.tab.id },
      func: extractAliExpressProduct,
    });
    const data = injection?.[0]?.result;
    if (!data) throw new Error('Die Seite lieferte keine Produktdaten.');
    fillPreview(data);
    showStatus(
      scanStatus,
      data.item_id ? 'Seite ausgelesen – bitte Angaben prüfen und senden.' : 'Seite ausgelesen, aber keine Produktseite erkannt.',
      data.item_id ? 'ok' : 'info',
    );
  } catch (error) {
    showStatus(scanStatus, `Auslesen fehlgeschlagen: ${error.message || error}`, 'error');
  }
}

async function submitCapture(event) {
  event.preventDefault();
  const sendStatus = $('sendStatus');
  hideStatus(sendStatus);
  if (!state.backendUrl || !state.captureToken) {
    $('settingsBox').open = true;
    showStatus(sendStatus, 'Bitte zuerst Backend-URL und Capture-Token speichern.', 'error');
    return;
  }
  const url = $('fUrl').value.trim();
  const title = $('fTitle').value.trim();
  const price = Number(String($('fPrice').value).replace(',', '.'));
  if (!/^https?:\/\//i.test(url) || !title || !Number.isFinite(price) || price < 0) {
    showStatus(sendStatus, 'URL, Titel und Preis sind Pflichtfelder.', 'error');
    return;
  }
  try {
    await requestBackendOrigin(state.backendUrl);
  } catch (error) {
    showStatus(sendStatus, error.message, 'error');
    return;
  }
  const payload = {
    url,
    title,
    price,
    shipping: Number(String($('fShipping').value || '0').replace(',', '.')) || 0,
    coins_discount: Number(String($('fCoins').value || '0').replace(',', '.')) || 0,
    coupon_discount: Number(String($('fCoupon').value || '0').replace(',', '.')) || 0,
    currency: 'EUR',
    warehouse: $('fWarehouse').value,
    vat_included: $('fVat').checked,
    seller: $('fSeller').value.trim(),
    raw: state.extracted?.raw || {},
  };
  const original = Number(String($('fOriginal').value || '').replace(',', '.'));
  if (Number.isFinite(original) && original > 0) payload.original_price = original;
  if ($('fCategory').value) payload.category = $('fCategory').value;
  const sendBtn = $('sendBtn');
  sendBtn.disabled = true;
  sendBtn.textContent = 'Sendet …';
  try {
    const result = await apiFetch('/api/v1/capture?include_alternatives=true', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    state.connected = true;
    updateBadge();
    renderResult(result);
    showStatus(sendStatus, 'Produkt an AliDeals gesendet.', 'ok');
  } catch (error) {
    showStatus(sendStatus, error.message || 'Senden fehlgeschlagen', 'error');
  } finally {
    sendBtn.disabled = false;
    sendBtn.textContent = 'An AliDeals senden';
  }
}

function renderResult(result) {
  const container = $('result');
  const calc = result.calculation;
  const totals = calc?.totals || {};
  const product = result.product || {};
  const warnings = calc?.warnings || [];
  const alternatives = result.alternatives || [];
  const appLink = `${state.backendUrl}/#/dashboard`;
  const escapedAppLink = esc(appLink);
  const altHtml = alternatives
    .map((alt) => {
      const href = safeHref(alt.product?.url);
      const label = esc(alt.product?.title || 'Alternative');
      return `<div class="alt">${
        href ? `<a href="${esc(href)}" target="_blank" rel="noreferrer noopener">${label}</a>` : `<span>${label}</span>`
      }<strong>− ${esc(formatEuro(alt.cheaper_by))}</strong></div>`;
    })
    .join('');
  container.innerHTML = `
    <div class="result-title">${esc(product.title || '')}</div>
    <div class="big">${esc(formatEuro(totals.landed_cost))}</div>
    <div class="muted">Landed Cost inkl. Zoll, Bearbeitung und offener MwSt.</div>
    <div class="grid">
      <div class="cell"><span>Warenwert</span><strong>${esc(formatEuro(totals.goods))}</strong></div>
      <div class="cell"><span>Versand</span><strong>${esc(formatEuro(totals.shipping))}</strong></div>
      <div class="cell"><span>Zoll</span><strong>${esc(formatEuro(totals.duty))}</strong></div>
      <div class="cell"><span>Bearbeitung</span><strong>${esc(formatEuro(totals.handling))}</strong></div>
      <div class="cell"><span>MwSt. offen</span><strong>${esc(formatEuro(totals.vat_due))}</strong></div>
      <div class="cell"><span>MwSt. enthalten</span><strong>${esc(formatEuro(totals.vat_included))}</strong></div>
    </div>
    ${
      warnings.length
        ? `<div class="warnings" style="margin-top:8px">${warnings.map((w) => `<div class="warning">${esc(w)}</div>`).join('')}</div>`
        : ''
    }
    ${
      alternatives.length
        ? `<div style="margin-top:10px"><strong style="font-size:12px">Günstigere Alternativen</strong><div class="alt-list">${altHtml}</div></div>`
        : ''
    }
    ${result.alternatives_error ? `<p class="muted" style="margin-top:6px">Alternativen: ${esc(result.alternatives_error)}</p>` : ''}
    <div class="buttons" style="margin-top:10px">
      <a href="${escapedAppLink}" target="_blank" rel="noreferrer noopener" style="text-decoration:none"><button class="secondary" type="button">In AliDeals öffnen</button></a>
    </div>
  `;
  container.classList.remove('hidden');
}

async function openApp() {
  if (!state.backendUrl) {
    $('settingsBox').open = true;
    showStatus($('settingsStatus'), 'Bitte zuerst die Backend-URL speichern.', 'info');
    return;
  }
  await chrome.tabs.create({ url: `${state.backendUrl}/#/dashboard` });
}

async function init() {
  const stored = await chrome.storage.local.get(['backendUrl', 'captureToken']);
  state.backendUrl = stored.backendUrl || '';
  state.captureToken = stored.captureToken || '';
  $('backendUrl').value = state.backendUrl;
  $('captureToken').value = state.captureToken;
  updateBadge();
  if (!state.backendUrl || !state.captureToken) $('settingsBox').open = true;
  state.tab = await currentTab();
  if (state.tab) {
    $('pageUrl').textContent = state.tab.url || '';
    $('pageTitle').textContent = state.tab.title || '';
    if (!/^https?:/i.test(state.tab.url || '')) {
      showStatus($('scanStatus'), 'Bitte eine AliExpress-Produktseite öffnen.', 'info');
    }
  }
  $('saveSettings').addEventListener('click', saveSettings);
  $('forgetSettings').addEventListener('click', forgetSettings);
  $('scanBtn').addEventListener('click', scanPage);
  $('openAppBtn').addEventListener('click', openApp);
  $('previewForm').addEventListener('submit', submitCapture);
}

document.addEventListener('DOMContentLoaded', init);
