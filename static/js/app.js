import { apiRequest } from './api.js';
import { BarcodeScanner } from './scanner.js';

const TARGET_LABELS = {
  lenovo: 'TARGET LENOVO',
  hp: 'TARGET HP',
  intel: 'TARGET INTEL 3ª',
};

const THEME_STORAGE_KEY = 'droid_wms_ui_prefs_v1';

const state = {
  products: [],
  expandedIds: new Set(),
  activeProductId: null,
  lastMovementId: null,
  reportData: null,
  activeReportTab: 'lenovo',
  ui: {
    theme: 'dark',
    accent: '#38bdf8',
    hsv: { h: 199, s: 0.77, v: 0.97 },
  },
  filters: {
    search: '',
    sort: 'esposto',
    quick: 'all',
    target: '',
    brand: '',
    ram: '',
    ssd: '',
    gpuOnly: '',
    maxPrice: '',
  },
};

const el = {
  list: document.getElementById('productList'),
  stats: document.getElementById('statsText'),
  searchInput: document.getElementById('searchInput'),
  filterDrawer: document.getElementById('filterDrawer'),
  filterToggleBtn: document.getElementById('filterToggleBtn'),
  menuDropdown: document.getElementById('menuDropdown'),
  toast: document.getElementById('toast'),
  toastText: document.getElementById('toastText'),
  toastUndoBtn: document.getElementById('toastUndoBtn'),
  eanProductLabel: document.getElementById('eanProductLabel'),
  eanCameraBox: document.getElementById('eanCameraBox'),
  eanScanStatus: document.getElementById('eanScanStatus'),
  eanManualInput: document.getElementById('eanManualInput'),
  priceProductLabel: document.getElementById('priceProductLabel'),
  priceInput: document.getElementById('priceInput'),
  noteProductLabel: document.getElementById('noteProductLabel'),
  noteTextarea: document.getElementById('noteTextarea'),
  deleteProductLabel: document.getElementById('deleteProductLabel'),
  backupList: document.getElementById('backupList'),
  movementsList: document.getElementById('movementsList'),
  reportContent: document.getElementById('reportContent'),
  themeToggleBtn: document.getElementById('themeToggleBtn'),
  paintBox: document.getElementById('paintBox'),
  paintCanvas: document.getElementById('paintCanvas'),
  paintCursor: document.getElementById('paintCursor'),
  paintHue: document.getElementById('paintHue'),
  paintHexInput: document.getElementById('paintHexInput'),
  paintSwatch: document.getElementById('paintSwatch'),
};

/* ---------- Theme & Paint Color Picker ---------- */
function hexToRgb(hex) {
  const clean = hex.replace('#', '');
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return null;
  const num = parseInt(clean, 16);
  return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
}

function rgbToHex(r, g, b) {
  return '#' + [r, g, b].map((x) => Math.max(0, Math.min(255, Math.round(x))).toString(16).padStart(2, '0')).join('');
}

function hsvToRgb(h, s, v) {
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  let r1 = 0, g1 = 0, b1 = 0;
  if (h < 60) [r1, g1, b1] = [c, x, 0];
  else if (h < 120) [r1, g1, b1] = [x, c, 0];
  else if (h < 180) [r1, g1, b1] = [0, c, x];
  else if (h < 240) [r1, g1, b1] = [0, x, c];
  else if (h < 300) [r1, g1, b1] = [x, 0, c];
  else [r1, g1, b1] = [c, 0, x];
  return { r: (r1 + m) * 255, g: (g1 + m) * 255, b: (b1 + m) * 255 };
}

function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  const s = max === 0 ? 0 : d / max;
  const v = max;
  if (d !== 0) {
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) * 60;
    else if (max === g) h = ((b - r) / d + 2) * 60;
    else h = ((r - g) / d + 4) * 60;
  }
  return { h, s, v };
}

function computeContrastForeground(hex) {
  const rgb = hexToRgb(hex);
  if (!rgb) return '#04131c';
  const luminance = (0.299 * rgb.r + 0.587 * rgb.g + 0.114 * rgb.b) / 255;
  return luminance > 0.58 ? '#09090b' : '#ffffff';
}

function applyUiPreferences({ persist = true } = {}) {
  const root = document.documentElement;
  if (state.ui.theme === 'light') {
    root.setAttribute('data-theme', 'light');
  } else {
    root.removeAttribute('data-theme');
  }
  root.style.setProperty('--accent', state.ui.accent);
  root.style.setProperty('--accent-fg', computeContrastForeground(state.ui.accent));

  if (el.themeToggleBtn) {
    el.themeToggleBtn.textContent = state.ui.theme === 'dark' ? '🌙 Tema Scuro (attivo)' : '☀️ Tema Chiaro (attivo)';
  }
  if (el.paintHexInput) el.paintHexInput.value = state.ui.accent.toUpperCase();
  if (el.paintSwatch) el.paintSwatch.style.background = state.ui.accent;
  if (el.paintHue) el.paintHue.value = String(Math.round(state.ui.hsv.h));

  if (persist) {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({ theme: state.ui.theme, accent: state.ui.accent }));
    } catch {}
  }
}

function renderPaintCanvas() {
  if (!el.paintCanvas) return;
  const ctx = el.paintCanvas.getContext('2d');
  const w = el.paintCanvas.width;
  const h = el.paintCanvas.height;

  ctx.fillStyle = `hsl(${state.ui.hsv.h}, 100%, 50%)`; ctx.fillRect(0, 0, w, h);  const whiteGrad = ctx.createLinearGradient(0, 0, w, 0); whiteGrad.addColorStop(0, 'rgba(255,255,255,1)'); whiteGrad.addColorStop(1, 'rgba(255,255,255,0)'); ctx.fillStyle = whiteGrad; ctx.fillRect(0, 0, w, h);  const blackGrad = ctx.createLinearGradient(0, 0, 0, h); blackGrad.addColorStop(0, 'rgba(0,0,0,0)'); blackGrad.addColorStop(1, 'rgba(0,0,0,1)'); ctx.fillStyle = blackGrad; ctx.fillRect(0, 0, w, h);  el.paintCursor.style.left = `${state.ui.hsv.s * 100}%`;
  el.paintCursor.style.top = `${(1 - state.ui.hsv.v) * 100}%`; }  function setAccentFromHsv(h, s, v) { state.ui.hsv = { h, s, v }; const { r, g, b } = hsvToRgb(h, s, v); state.ui.accent = rgbToHex(r, g, b); applyUiPreferences(); renderPaintCanvas(); }  function setAccentFromHex(hex) { const norm = hex.startsWith('#') ? hex : `#${hex}`;
  const rgb = hexToRgb(norm);
  if (!rgb) return false;
  state.ui.accent = norm.toLowerCase();
  state.ui.hsv = rgbToHsv(rgb.r, rgb.g, rgb.b);
  applyUiPreferences();
  renderPaintCanvas();
  return true;
}

function initUiPreferences() {
  try {
    const raw = localStorage.getItem(THEME_STORAGE_KEY);
    if (raw) {
      const saved = JSON.parse(raw);
      if (saved.theme === 'light' || saved.theme === 'dark') state.ui.theme = saved.theme;
      if (saved.accent && hexToRgb(saved.accent)) {
        state.ui.accent = saved.accent;
        const rgb = hexToRgb(saved.accent);
        state.ui.hsv = rgbToHsv(rgb.r, rgb.g, rgb.b);
      }
    }
  } catch {}
  applyUiPreferences({ persist: false });
}

/* ---------- Helpers ---------- */
let toastTimer = null;
function showToast(message, { undoMovementId = null } = {}) {
  el.toastText.textContent = message;
  state.lastMovementId = undoMovementId;
  el.toastUndoBtn.classList.toggle('hidden', !undoMovementId);
  el.toast.classList.add('toast--visible');

  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.toast.classList.remove('toast--visible');
    state.lastMovementId = null;
  }, undoMovementId ? 4200 : 2500);
}

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatPrice(price) {
  if (price === null || price === undefined || Number.isNaN(Number(price))) return 'N/A';
  return `€ ${Number(price).toFixed(2).replace('.', ',')}`; }  function indexProduct(p) { const specText = Object.values(p.specs || {}).join(' '); p._search = `${p.titolo} ${p.codice_mw || ''}${p.ean || ''} ${p.note || ''}${specText}`.toLowerCase();
  return p;
}

const scanner = new BarcodeScanner({
  videoEl: document.getElementById('eanVideo'),
  onStatus: (msg) => {
    el.eanScanStatus.textContent = msg;
    el.eanScanStatus.classList.toggle('hidden', !msg);
  },
  onDetected: async (ean) => {
    el.eanManualInput.value = ean;
    if (state.activeProductId) {
      await saveProductEan(state.activeProductId, ean);
    }
  },
});

function openDialog(id) {
  const dlg = document.getElementById(id);
  if (dlg && !dlg.open) dlg.showModal();
  if (id === 'customizeModal') renderPaintCanvas();
}

function closeDialog(id) {
  if (id === 'eanScanModal') scanner.stop();
  const dlg = document.getElementById(id);
  if (dlg && dlg.open) dlg.close();
}

function populateDynamicFilters() {
  const brands = [...new Set(state.products.map((p) => p.meta.marchio).filter(Boolean))].sort();
  const brandSelect = document.getElementById('fBrand');
  const curBrand = brandSelect.value;
  brandSelect.innerHTML = '<option value="">Tutti i marchi</option>' +
    brands.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join('');
  brandSelect.value = brands.includes(curBrand) ? curBrand : '';

  const ramOrder = ['4 GB', '8 GB', '12 GB', '16 GB', '24 GB', '32 GB', '64 GB'];
  const rams = [...new Set(state.products.map((p) => p.meta.ram).filter(Boolean))]
    .sort((a, b) => ramOrder.indexOf(a) - ramOrder.indexOf(b));
  const ramSelect = document.getElementById('fRam');
  const curRam = ramSelect.value;
  ramSelect.innerHTML = '<option value="">Tutte</option>' +
    rams.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join('');
  ramSelect.value = rams.includes(curRam) ? curRam : '';

  const ssdOrder = ['64 GB', '128 GB', '256 GB', '512 GB', '1 TB', '2 TB'];
  const ssds = [...new Set(state.products.map((p) => p.meta.ssd).filter(Boolean))]
    .sort((a, b) => ssdOrder.indexOf(a) - ssdOrder.indexOf(b));
  const ssdSelect = document.getElementById('fSsd');
  const curSsd = ssdSelect.value;
  ssdSelect.innerHTML = '<option value="">Tutte</option>' +
    ssds.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
  ssdSelect.value = ssds.includes(curSsd) ? curSsd : '';
}

function getFilteredProducts() {
  const f = state.filters;
  const terms = f.search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const maxP = f.maxPrice ? Number(f.maxPrice) : null;

  const filtered = state.products.filter((p) => {
    if (terms.length && !terms.every((t) => p._search.includes(t))) return false;
    if (f.quick === 'esposti' && !p.esposto) return false;
    if (f.quick === 'non_esposti' && p.esposto) return false;
    if (f.quick === 'changed' && p.delta_oggi === 0) return false;
    if (f.quick === 'restock' && (!p.esposto || p.giacenza > 1)) return false;

    const targets = p.meta.targets || [];
    if (f.target === 'all_target' && targets.length === 0) return false;
    if (f.target === 'no_target' && targets.length > 0) return false;
    if (f.target && f.target !== 'all_target' && f.target !== 'no_target' && !targets.includes(f.target)) return false;

    if (f.brand && p.meta.marchio !== f.brand) return false;
    if (f.ram && p.meta.ram !== f.ram) return false;
    if (f.ssd && p.meta.ssd !== f.ssd) return false;
    if (f.gpuOnly === 'yes' && !p.meta.gpu_dedicata) return false;
    if (maxP !== null && (p.prezzo === null || p.prezzo > maxP)) return false;

    return true;
  });

  filtered.sort((a, b) => {
    switch (f.sort) {
      case 'price_asc':
        return (a.prezzo ?? 999999) - (b.prezzo ?? 999999);
      case 'price_desc':
        return (b.prezzo ?? -1) - (a.prezzo ?? -1);
      case 'qty_desc':
        return b.giacenza - a.giacenza;
      case 'qty_asc':
        return a.giacenza - b.giacenza;
      case 'name_asc':
        return a.titolo.localeCompare(b.titolo, 'it');
      case 'esposto':
      default:
        if (a.esposto !== b.esposto) return a.esposto ? -1 : 1;
        return a.titolo.localeCompare(b.titolo, 'it');
    }
  });

  return filtered;
}

function renderCardHtml(p) {
  const expanded = state.expandedIds.has(p.id);
  const targets = p.meta.targets || [];

  const targetBadges = targets
    .map((key) => `<span class="badge badge--target">${escapeHtml(TARGET_LABELS[key] || key.toUpperCase())}</span>`)
    .join('');

  const gpuBadge = p.meta.gpu_dedicata
    ? `<span class="badge badge--gpu">GPU: ${escapeHtml(p.meta.gpu_dedicata)}</span>`
    : '';

  const pimBadge = p.codice_mw
    ? `<span class="badge badge--interactive" data-action="copy-pim">PIM: ${escapeHtml(p.codice_mw)}</span>`
    : '';

  const eanBadge = p.ean
    ? `<span class="badge badge--interactive" data-action="scan-ean" title="Modifica o riscansiona EAN">EAN: ${escapeHtml(p.ean)}</span>`
    : `<button type="button" class="badge badge--ean-add" data-action="scan-ean">📷 +EAN</button>`;

  const hwChips = [p.meta.screen, p.meta.ram, p.meta.ssd]
    .filter(Boolean)
    .map((chip) => `<span class="badge">${escapeHtml(chip)}</span>`)
    .join('');

  const noteBanner = p.note
    ? `<div class="card__note-banner" data-action="edit-note"><span>📝 ${escapeHtml(p.note)}</span><span>Modifica</span></div>`
    : '';

  const deltaHtml = p.delta_oggi !== 0
    ? `<span class="delta-pill ${p.delta_oggi > 0 ? 'delta-pill--pos' : 'delta-pill--neg'}">${p.delta_oggi > 0 ? '+' : ''}${p.delta_oggi}</span>`
    : '';

  let specsDrawer = '';
  if (expanded) {
    const entries = Object.entries(p.specs || {});
    specsDrawer = `
      <div class="card__specs">
        <div class="spec-grid">
          ${entries.map(([k, v]) => `<div><strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}</div>`).join('')}
        </div>
        <div class="grid-2">
          <button type="button" class="btn btn--secondary btn--full" data-action="edit-note">📝 Note prodotto</button>
          <button type="button" class="btn btn--danger btn--full" data-action="delete">Elimina</button>
        </div>
      </div>
    `;
  }

  return `
    <article class="card ${p.esposto ? 'card--esposto' : ''}" data-id="${p.id}">
      <div class="card__top">
        <h2 class="card__title">${escapeHtml(p.titolo)}</h2>
        <button type="button" class="card__price ${p.prezzo === null ? 'card__price--na' : ''}" data-action="edit-price">
          ${formatPrice(p.prezzo)}
        </button>
      </div>

      <div class="badge-row">
        ${pimBadge}
        ${eanBadge}${gpuBadge}
        ${targetBadges}${hwChips}
      </div>

      ${noteBanner}

      <div class="card__footer">
        <div class="row">
          <button type="button" class="esposto-pill ${p.esposto ? 'esposto-pill--active' : ''}" data-action="toggle-esposto">
            ${p.esposto ? 'ESPOSTO: SÌ' : 'ESPOSTO: NO'}
          </button>
          <button type="button" class="btn btn--secondary btn--icon" data-action="edit-note" title="Note">📝</button>
          <button type="button" class="btn btn--secondary btn--icon" data-action="toggle-specs" title="Dettagli">
            ${expanded ? '▲' : '▼'}
          </button>
        </div>

        <div class="stepper">
          ${deltaHtml}
          <button type="button" class="stepper__btn" data-action="dec">−</button>
          <span class="stepper__val">${p.giacenza}</span>
          <button type="button" class="stepper__btn" data-action="inc">+</button>
        </div>
      </div>

      ${specsDrawer}
    </article>
  `;
}

function updateStatsSummary(items = getFilteredProducts()) {
  const totalPcs = items.reduce((acc, p) => acc + p.giacenza, 0);
  const espostiCount = items.filter((p) => p.esposto).length;
  el.stats.textContent = `${items.length} modelli • ${totalPcs} pz totali • ${espostiCount} esposti`; }  function updateFilterBadge() { const activeCount = [ state.filters.target, state.filters.brand, state.filters.ram, state.filters.ssd, state.filters.gpuOnly, state.filters.maxPrice, ].filter(Boolean).length; el.filterToggleBtn.textContent = activeCount > 0 ? `Filtri (${activeCount})` : 'Filtri';
}

function renderList() {
  const items = getFilteredProducts();
  updateStatsSummary(items);
  updateFilterBadge();

  if (items.length === 0) {
    el.list.innerHTML = '<div class="card text-muted text-sm">Nessun prodotto corrisponde ai filtri attivi.</div>';
    return;
  }
  el.list.innerHTML = items.map(renderCardHtml).join('');
}

function patchSingleProduct(updated) {
  const indexed = indexProduct(updated);
  const idx = state.products.findIndex((p) => p.id === indexed.id);
  if (idx === -1) {
    state.products.unshift(indexed);
    populateDynamicFilters();
    try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; }
    return;
  }

  state.products[idx] = indexed;
  const existingNode = el.list.querySelector(`article.card[data-id="${indexed.id}"]`); if (!existingNode) { try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; } return; }  const tpl = document.createElement('template'); tpl.innerHTML = renderCardHtml(indexed).trim(); existingNode.replaceWith(tpl.content.firstElementChild); updateStatsSummary(); }  async function loadProducts() { const data = await apiRequest('/api/products'); state.products = (data.products || []).map(indexProduct); populateDynamicFilters(); try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; } }  async function saveProductEan(id, ean) { try { const updated = await apiRequest(`/api/ean/${id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ean }),
    });
    patchSingleProduct(updated);
    closeDialog('eanScanModal');
    showToast(`EAN ${updated.ean} salvato!`); } catch (err) { showToast(err.message); } }  async function openEanModal(id) { const product = state.products.find((p) => p.id === id); if (!product) return;  state.activeProductId = id; el.eanProductLabel.textContent = product.titolo; el.eanManualInput.value = product.ean || ''; el.eanCameraBox.classList.add('hidden'); el.eanScanStatus.classList.add('hidden'); openDialog('eanScanModal');  const started = await scanner.startLive(); el.eanCameraBox.classList.toggle('hidden', !started); }  async function handleOptimisticQty(product, delta) { if (delta < 0 && product.giacenza <= 0) return;  const snapshot = { ...product }; const optimistic = indexProduct({ ...product, giacenza: Math.max(0, product.giacenza + delta), delta_oggi: product.delta_oggi + delta, }); patchSingleProduct(optimistic);  try { const confirmed = await apiRequest(`/api/qty/${product.id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ delta }),
    });
    patchSingleProduct(confirmed);
    if (confirmed.movement_id) {
      const sign = delta > 0 ? '+1' : '-1';
      showToast(`Giacenza ${sign} (${confirmed.giacenza} pz)`, { undoMovementId: confirmed.movement_id });
    }
  } catch (err) {
    patchSingleProduct(snapshot);
    showToast(err.message);
  }
}

async function handleOptimisticEsposto(product) {
  const snapshot = { ...product };
  const nextState = !product.esposto;
  patchSingleProduct(indexProduct({ ...product, esposto: nextState }));

  try {
    const confirmed = await apiRequest(`/api/esposto/${product.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ esposto: nextState }), }); patchSingleProduct(confirmed); } catch (err) { patchSingleProduct(snapshot); showToast(err.message); } }  async function handleCardAction(action, id) { const product = state.products.find((p) => p.id === id); if (!product) return;  switch (action) { case 'inc': await handleOptimisticQty(product, 1); break; case 'dec': await handleOptimisticQty(product, -1); break; case 'toggle-esposto': await handleOptimisticEsposto(product); break; case 'edit-price': state.activeProductId = id; el.priceProductLabel.textContent = product.titolo; el.priceInput.value = product.prezzo !== null ? String(product.prezzo).replace('.', ',') : ''; openDialog('editPriceModal'); el.priceInput.focus(); el.priceInput.select(); break; case 'edit-note': state.activeProductId = id; el.noteProductLabel.textContent = product.titolo; el.noteTextarea.value = product.note || ''; openDialog('editNoteModal'); el.noteTextarea.focus(); break; case 'scan-ean': await openEanModal(id); break; case 'copy-pim': if (navigator.clipboard && product.codice_mw) { await navigator.clipboard.writeText(product.codice_mw); showToast(`PIM ${product.codice_mw} copiato`);
      }
      break;
    case 'toggle-specs':
      if (state.expandedIds.has(id)) {
        state.expandedIds.delete(id);
      } else {
        state.expandedIds.add(id);
      }
      patchSingleProduct(product);
      break;
    case 'delete':
      state.activeProductId = id;
      el.deleteProductLabel.textContent = product.titolo;
      openDialog('deleteConfirmModal');
      break;
  }
}

/* ---------- Reports (Lenovo / Intel / HP) ---------- */
function renderActiveReportTab() {
  const data = state.reportData;
  if (!data) return;

  document.querySelectorAll('[data-report-tab]').forEach((btn) => {
    btn.classList.toggle('tab-btn--active', btn.dataset.reportTab === state.activeReportTab);
  });

  const metaHtml = `
    <div class="report-meta">
      <strong>${escapeHtml(data.meta.promoter)}</strong> •${escapeHtml(data.meta.store)}<br>
      <span class="text-muted">Data: ${escapeHtml(data.meta.date)} • Orario: ${escapeHtml(data.meta.hours)}</span>
    </div>
  `;

  if (state.activeReportTab === 'lenovo' || state.activeReportTab === 'intel') {
    const block = data[state.activeReportTab];
    const itemsHtml = block.items.length
      ? block.items
          .map(
            (it) => `
            <div class="report-row">
              <div>
                <strong>${escapeHtml(it.modello)}</strong><br>
                <span class="text-muted">PIM: ${escapeHtml(it.pim)} • Prezzo: ${escapeHtml(it.prezzo_fmt)}</span>
              </div>
              <strong>Q.tà: ${it.quantita}</strong>
            </div>
          `
          )
          .join('')
      : '<div class="text-muted text-sm">Nessuna vendita registrata oggi.</div>';

    el.reportContent.innerHTML = `
      ${metaHtml}
      <div class="report-group mb-12">${itemsHtml}</div>
      <button type="button" id="copyReportTextBtn" class="btn btn--full">📋 Copia report testo</button>
    `;
    return;
  }

  // Report HP (OmniBook 5, OmniBook 7, OmniBook X, Altri HP con media prezzi semplice)
  const sectionsHtml = data.hp.sections
    .map((sec) => {
      const rows = sec.items.length
        ? sec.items
            .map(
              (it) => `
              <div class="report-row">
                <div><strong>${escapeHtml(it.modello)}</strong></div>
                <div class="text-sm">${escapeHtml(it.prezzo_fmt)} • <strong>x${it.quantita}</strong></div>
              </div>
            `
            )
            .join('')
        : '<div class="text-muted text-sm">Nessun modello venduto</div>';

      return `
        <div class="report-group">
          <div class="report-group__head">
            <span>${escapeHtml(sec.categoria)}</span>
            <span>${sec.items.length} modelli</span>
          </div>
          ${rows}
          <div class="report-avg">
            <span>Media prezzo ${escapeHtml(sec.categoria)}</span>
            <span>${escapeHtml(sec.media_prezzo_fmt)}</span>
          </div>
        </div>
      `;
    })
    .join('');

  el.reportContent.innerHTML = `
    ${metaHtml}${sectionsHtml}
    <button type="button" id="copyReportTextBtn" class="btn btn--full">📋 Copia report HP</button>
  `;
}

async function openReportsDialog() {
  openDialog('reportsModal');
  el.reportContent.innerHTML = '<div class="text-muted text-sm">Generazione report in corso...</div>';
  try {
    state.reportData = await apiRequest('/api/reports');
    renderActiveReportTab();
  } catch (err) {
    el.reportContent.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`;
  }
}

async function openMovementsDialog() {
  openDialog('movementsModal');
  el.movementsList.innerHTML = '<div class="text-muted text-sm">Caricamento movimenti...</div>';
  try {
    const data = await apiRequest('/api/movements');
    const list = data.movements || [];
    if (!list.length) {
      el.movementsList.innerHTML = '<div class="text-muted text-sm">Nessun movimento registrato oggi.</div>';
      return;
    }
    el.movementsList.innerHTML = list
      .map((m) => {
        const cls = m.delta > 0 ? 'text-emerald' : 'text-rose';
        const sign = m.delta > 0 ? `+${m.delta}` : `${m.delta}`;
        return `
          <div class="mov-row">
            <div>
              <strong>${escapeHtml(m.titolo_snapshot)}</strong><br>
              <span class="text-muted">${escapeHtml(m.ora || '')} • ${m.giacenza_prima} →${m.giacenza_dopo} pz</span>
            </div>
            <strong class="${cls}">${sign}</strong>
          </div>
        `;
      })
      .join('');
  } catch (err) {
    el.movementsList.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`;
  }
}

async function openBackupDialog() {
  openDialog('backupModal');
  el.backupList.innerHTML = '<div class="text-muted text-sm">Caricamento backup...</div>';
  try {
    const data = await apiRequest('/api/backups');
    const files = data.backups || [];
    if (!files.length) {
      el.backupList.innerHTML = '<div class="text-muted text-sm">Nessun backup disponibile.</div>';
      return;
    }
    el.backupList.innerHTML = files
      .map(
        (b) => `
        <div class="row row--between mb-8">
          <div class="text-sm">
            <strong>${escapeHtml(b.name)}</strong><br>
            <span class="text-muted">${escapeHtml(b.size_kb)} KB • ${escapeHtml(b.mtime)}</span>
          </div>
          <a class="btn btn--secondary" href="/api/backups/${encodeURIComponent(b.name)}">Scarica</a>
        </div>
      `
      )
      .join('');
  } catch (err) {
    el.backupList.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`; } }  function bindEvents() { el.list.addEventListener('click', (ev) => { const actionEl = ev.target.closest('[data-action]'); if (!actionEl) return; const cardEl = actionEl.closest('[data-id]'); if (!cardEl) return; handleCardAction(actionEl.dataset.action, Number(cardEl.dataset.id)); });  el.toastUndoBtn.addEventListener('click', async () => { const mid = state.lastMovementId; if (!mid) return; el.toast.classList.remove('toast--visible'); state.lastMovementId = null; try { const restored = await apiRequest(`/api/undo/${mid}`, { method: 'POST' });
      patchSingleProduct(restored);
      showToast('Movimento annullato');
    } catch (err) {
      showToast(err.message);
    }
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.key === '/' && document.activeElement !== el.searchInput && !document.querySelector('dialog[open]')) {
      ev.preventDefault();
      el.searchInput.focus();
    }
  });

  el.searchInput.addEventListener('input', (ev) => {
    state.filters.search = ev.target.value;
    try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; }
  });

  const filterBindings = [
    ['sortSelect', 'sort'],
    ['quickFilter', 'quick'],
    ['fTarget', 'target'],
    ['fBrand', 'brand'],
    ['fRam', 'ram'],
    ['fSsd', 'ssd'],
    ['fGpu', 'gpuOnly'],
    ['fMaxPrice', 'maxPrice'],
  ];

  for (const [domId, key] of filterBindings) {
    const node = document.getElementById(domId);
    node.addEventListener(node.tagName === 'INPUT' ? 'input' : 'change', (ev) => {
      state.filters[key] = ev.target.value;
      try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; }
    });
  }

  document.getElementById('resetFiltersBtn').addEventListener('click', () => {
    Object.assign(state.filters, {
      search: '',
      sort: 'esposto',
      quick: 'all',
      target: '',
      brand: '',
      ram: '',
      ssd: '',
      gpuOnly: '',
      maxPrice: '',
    });
    el.searchInput.value = '';
    for (const [domId, key] of filterBindings) {
      document.getElementById(domId).value = state.filters[key];
    }
    try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; }
  });

  el.filterToggleBtn.addEventListener('click', () => {
    el.filterDrawer.classList.toggle('hidden');
  });

  const menuBtn = document.getElementById('menuToggleBtn');
  menuBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    el.menuDropdown.classList.toggle('hidden');
  });

  document.addEventListener('click', (ev) => {
    if (!el.menuDropdown.contains(ev.target) && ev.target !== menuBtn) {
      el.menuDropdown.classList.add('hidden');
    }
  });

  el.menuDropdown.addEventListener('click', async (ev) => {
    const item = ev.target.closest('[data-menu]');
    if (!item) return;
    el.menuDropdown.classList.add('hidden');

    switch (item.dataset.menu) {
      case 'add-product':
        openDialog('addProductModal');
        break;
      case 'import-csv':
        openDialog('importCsvModal');
        break;
      case 'reports':
        await openReportsDialog();
        break;
      case 'movements':
        await openMovementsDialog();
        break;
      case 'customize':
        openDialog('customizeModal');
        break;
      case 'backups':
        await openBackupDialog();
        break;
      case 'close-day':
        openDialog('closeDayModal');
        break;
      case 'logout':
        await apiRequest('/api/logout', { method: 'POST' });
        window.location.href = '/login';
        break;
    }
  });

  // Report tabs & copy
  document.getElementById('reportsModal').addEventListener('click', async (ev) => {
    const tabBtn = ev.target.closest('[data-report-tab]');
    if (tabBtn) {
      state.activeReportTab = tabBtn.dataset.reportTab;
      renderActiveReportTab();
      return;
    }
    if (ev.target.id === 'copyReportTextBtn' && state.reportData) {
      const text = state.reportData[state.activeReportTab].text;
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(text);
        showToast('Report copiato negli appunti!');
      }
    }
  });

  // Customize: Theme switch & Paint Color Picker
  el.themeToggleBtn.addEventListener('click', () => {
    state.ui.theme = state.ui.theme === 'dark' ? 'light' : 'dark';
    applyUiPreferences();
  });

  let pickingColor = false;
  const pickAtEvent = (ev) => {
    const rect = el.paintBox.getBoundingClientRect();
    const clientX = ev.touches ? ev.touches[0].clientX : ev.clientX;
    const clientY = ev.touches ? ev.touches[0].clientY : ev.clientY;
    const s = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const v = Math.max(0, Math.min(1, 1 - (clientY - rect.top) / rect.height));
    setAccentFromHsv(state.ui.hsv.h, s, v);
  };

  el.paintBox.addEventListener('pointerdown', (ev) => {
    pickingColor = true;
    el.paintBox.setPointerCapture(ev.pointerId);
    pickAtEvent(ev);
  });
  el.paintBox.addEventListener('pointermove', (ev) => {
    if (pickingColor) pickAtEvent(ev);
  });
  el.paintBox.addEventListener('pointerup', () => { pickingColor = false; });

  el.paintHue.addEventListener('input', (ev) => {
    setAccentFromHsv(Number(ev.target.value), state.ui.hsv.s, state.ui.hsv.v);
  });

  el.paintHexInput.addEventListener('input', (ev) => {
    setAccentFromHex(ev.target.value.trim());
  });

  document.querySelectorAll('[data-preset-hex]').forEach((btn) => {
    btn.addEventListener('click', () => setAccentFromHex(btn.dataset.presetHex));
  });

  // Dialog close
  document.querySelectorAll('[data-close-dialog]').forEach((btn) => {
    btn.addEventListener('click', () => closeDialog(btn.dataset.closeDialog));
  });

  document.querySelectorAll('dialog.sheet-dialog').forEach((dlg) => {
    dlg.addEventListener('click', (ev) => {
      if (ev.target === dlg) closeDialog(dlg.id);
    });
    dlg.addEventListener('close', () => {
      if (dlg.id === 'eanScanModal') scanner.stop();
    });
  });

  // EAN form & photo
  document.getElementById('eanManualForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.activeProductId) return;
    await saveProductEan(state.activeProductId, el.eanManualInput.value.trim());
  });

  const photoInput = document.getElementById('eanPhotoInput');
  document.getElementById('eanPhotoTrigger').addEventListener('click', () => photoInput.click());
  photoInput.addEventListener('change', async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = '';
    if (file) await scanner.decodeImageFile(file);
  });

  // Price form
  document.getElementById('editPriceForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/price/${state.activeProductId}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prezzo: el.priceInput.value.trim() }), }); patchSingleProduct(updated); closeDialog('editPriceModal'); showToast('Prezzo aggiornato'); } catch (err) { showToast(err.message); } });  document.getElementById('clearPriceBtn').addEventListener('click', async () => { if (!state.activeProductId) return; try { const updated = await apiRequest(`/api/price/${state.activeProductId}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prezzo: '' }),
      });
      patchSingleProduct(updated);
      closeDialog('editPriceModal');
      showToast('Prezzo impostato su N/A');
    } catch (err) {
      showToast(err.message);
    }
  });

  // Note form
  document.getElementById('editNoteForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/note/${state.activeProductId}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note: el.noteTextarea.value }), }); patchSingleProduct(updated); closeDialog('editNoteModal'); showToast('Nota salvata'); } catch (err) { showToast(err.message); } });  // Delete confirm
  document.getElementById('confirmDeleteBtn').addEventListener('click', async () => { const id = state.activeProductId; if (!id) return; try { await apiRequest(`/api/products/${id}`, { method: 'DELETE' });
      state.products = state.products.filter((p) => p.id !== id);
      closeDialog('deleteConfirmModal');
      try { renderList(); } catch (e) { el.stats.textContent = "ERRORE RENDER: " + e.message; }
      showToast('Prodotto eliminato');
    } catch (err) {
      showToast(err.message);
    }
  });

  // New product
  document.getElementById('addProductForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const payload = Object.fromEntries(new FormData(ev.target).entries());
    try {
      const created = await apiRequest('/api/products', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      patchSingleProduct(created);
      ev.target.reset();
      closeDialog('addProductModal');
      showToast('Prodotto aggiunto');
    } catch (err) {
      showToast(err.message);
    }
  });

  // Import CSV
  document.getElementById('importCsvForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fileInput = document.getElementById('csvFileInput');
    if (!fileInput.files || !fileInput.files[0]) return;
    const fd = new FormData();
    fd.append('file', fileInput.files[0]);
    try {
      const res = await apiRequest('/api/import-csv', { method: 'POST', body: fd });
      await loadProducts();
      ev.target.reset();
      closeDialog('importCsvModal');
      showToast(`Importati: ${res.inseriti} nuovi,${res.aggiornati} aggiornati`);
    } catch (err) {
      showToast(err.message);
    }
  });

  // Close day
  document.getElementById('closeDayForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const pin = document.getElementById('closeDayPin').value.trim();
    try {
      await apiRequest('/api/close-day', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin }),
      });
      ev.target.reset();
      closeDialog('closeDayModal');
      await loadProducts();
      showToast('Backup salvato e contatori azzerati!');
    } catch (err) {
      showToast(err.message);
    }
  });
}

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').then((reg) => reg.update()).catch(() => {});
}

initUiPreferences();
bindEvents();
loadProducts().catch((err) => showToast(err.message));
