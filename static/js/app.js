import { apiRequest } from './api.js?v=6.1.4';
import { BarcodeScanner } from './scanner.js?v=6.1.4';

const TARGET_LABELS = { lenovo: 'TARGET LENOVO', hp: 'TARGET HP', intel: 'TARGET INTEL 3ª' };
const THEME_STORAGE_KEY = 'droid_wms_ui_prefs_v1';
const MAP_ZOOM_STORAGE_KEY = 'droid_wms_map_zoom_v1';
const ASSIGN_MAX_RESULTS = 30;
const MAX_CSV_BYTES = 5 * 1024 * 1024; // allineato a services/csv_importer.py
const DEFAULT_TAVOLI = [
  { id: 1, nome: 'Bancali' },
  { id: 2, nome: 'Professionali' },
  { id: 3, nome: 'Ultraportabilità' },
  { id: 4, nome: 'Gaming' },
  { id: 5, nome: 'Scuola e Tempo Libero 1' },
  { id: 6, nome: 'Scuola e Tempo Libero 2' },
];

const state = {
  products: [],
  tavoli: [...DEFAULT_TAVOLI],
  viewMode: 'list',
  expandedIds: new Set(),
  activeProductId: null,
  lastMovementId: null,
  reportData: null,
  activeReportTab: 'lenovo',
  locDraft: { tavolo: 2, lato: 'interna', posizione: 1 },
  selectedMapSlot: null,
  assignTargetSlot: null,
  ui: { theme: 'dark', activeTarget: 'accent', accent: '#38bdf8', esposto: '#34d399', neg: '#f472b6', pos: '#c084fc', hsv: { h: 199, s: 0.77, v: 0.97 } },
  filters: { search: '', sort: 'esposto', quick: 'all', target: '', brand: '', ram: '', ssd: '', gpuOnly: '', table: '', maxPrice: '' },
};

const el = {
  list: document.getElementById('productList'),
  mapView: document.getElementById('storeMapView'),
  mapRowTop: document.getElementById('mapRowTop'),
  mapRowBottom: document.getElementById('mapRowBottom'),
  mapInspector: document.getElementById('mapInspector'),
  mapFrame: document.getElementById('mapFrame'),
  mapScroll: document.getElementById('mapScroll'),
  storeMap: document.getElementById('storeMap'),
  mapZoomBtn: document.getElementById('mapZoomBtn'),
  mapScrollHint: document.getElementById('mapScrollHint'),
  viewListBtn: document.getElementById('viewListBtn'),
  viewMapBtn: document.getElementById('viewMapBtn'),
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
  reportContent: document.getElementById('reportContent'),
  themeToggleBtn: document.getElementById('themeToggleBtn'),
  paintBox: document.getElementById('paintBox'),
  paintCanvas: document.getElementById('paintCanvas'),
  paintCursor: document.getElementById('paintCursor'),
  paintHue: document.getElementById('paintHue'),
  paintHexInput: document.getElementById('paintHexInput'),
  paintSwatch: document.getElementById('paintSwatch'),
};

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
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  const s = max === 0 ? 0 : d / max;
  if (d !== 0) {
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) * 60;
    else if (max === g) h = ((b - r) / d + 2) * 60;
    else h = ((r - g) / d + 4) * 60;
  }
  return { h, s, v: max };
}

function getTargetColor(target = state.ui.activeTarget) {
  return state.ui[target] || state.ui.accent;
}

function syncPickerToActiveTarget() {
  const hex = getTargetColor();
  const rgb = hexToRgb(hex);
  if (rgb) state.ui.hsv = rgbToHsv(rgb.r, rgb.g, rgb.b);
  if (el.paintHexInput) el.paintHexInput.value = hex.toUpperCase();
  if (el.paintSwatch) el.paintSwatch.style.background = hex;
  if (el.paintHue) el.paintHue.value = String(Math.round(state.ui.hsv.h));
  document.querySelectorAll('[data-color-target]').forEach((btn) => {
    btn.classList.toggle('tab-btn--active', btn.dataset.colorTarget === state.ui.activeTarget);
  });
  renderPaintCanvas();
}

function relativeLuminance({ r, g, b }) {
  const lin = (c) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrastRatio(a, b) {
  const [hi, lo] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// Colore scelto dall'utente usato come TESTO: se su questo tema non si legge (es. giallo
// su bianco, blu scuro su nero), lo scurisce/schiarisce quanto basta per contrasto >= 4.5:1.
function readableTextColor(hex, theme) {
  const rgb = hexToRgb(hex);
  if (!rgb) return hex;
  const bg = theme === 'light' ? { r: 238, g: 240, b: 244 } : { r: 24, g: 24, b: 31 };
  const toward = theme === 'light' ? 0 : 255;
  for (let t = 0; t <= 1.0001; t += 0.05) {
    const mixed = {
      r: Math.round(rgb.r + (toward - rgb.r) * t),
      g: Math.round(rgb.g + (toward - rgb.g) * t),
      b: Math.round(rgb.b + (toward - rgb.b) * t),
    };
    if (contrastRatio(mixed, bg) >= 4.5) return rgbToHex(mixed.r, mixed.g, mixed.b);
  }
  return theme === 'light' ? '#000000' : '#ffffff';
}

function applyUiPreferences({ persist = true } = {}) {
  const root = document.documentElement;
  if (state.ui.theme === 'light') root.setAttribute('data-theme', 'light');
  else root.removeAttribute('data-theme');
  const rgb = hexToRgb(state.ui.accent);
  // testo sopra il colore pieno: nero o bianco, quello con più contrasto
  const fg = rgb && contrastRatio(rgb, { r: 9, g: 9, b: 11 }) >= contrastRatio(rgb, { r: 255, g: 255, b: 255 }) ? '#09090b' : '#ffffff';
  root.style.setProperty('--accent', state.ui.accent);
  root.style.setProperty('--accent-fg', fg);
  root.style.setProperty('--accent-text', readableTextColor(state.ui.accent, state.ui.theme));
  root.style.setProperty('--esposto-color', state.ui.esposto);
  root.style.setProperty('--esposto-fg', readableTextColor(state.ui.esposto, state.ui.theme));
  root.style.setProperty('--delta-neg-color', state.ui.neg);
  root.style.setProperty('--delta-neg-fg', readableTextColor(state.ui.neg, state.ui.theme));
  root.style.setProperty('--delta-pos-color', state.ui.pos);
  root.style.setProperty('--delta-pos-fg', readableTextColor(state.ui.pos, state.ui.theme));

  if (el.themeToggleBtn) el.themeToggleBtn.textContent = state.ui.theme === 'dark' ? '🌙 Tema Scuro (attivo)' : '☀️ Tema Chiaro (attivo)';
  const activeHex = getTargetColor();
  if (el.paintHexInput) el.paintHexInput.value = activeHex.toUpperCase();
  if (el.paintSwatch) el.paintSwatch.style.background = activeHex;
  if (el.paintHue) el.paintHue.value = String(Math.round(state.ui.hsv.h));

  if (persist) {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({
        theme: state.ui.theme,
        accent: state.ui.accent,
        esposto: state.ui.esposto,
        neg: state.ui.neg,
        pos: state.ui.pos,
      }));
    } catch {}
  }
}

function renderPaintCanvas() {
  if (!el.paintCanvas) return;
  const ctx = el.paintCanvas.getContext('2d');
  const w = el.paintCanvas.width, h = el.paintCanvas.height;
  ctx.fillStyle = `hsl(${state.ui.hsv.h}, 100%, 50%)`;
  ctx.fillRect(0, 0, w, h);
  const wg = ctx.createLinearGradient(0, 0, w, 0);
  wg.addColorStop(0, 'rgba(255,255,255,1)');
  wg.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = wg;
  ctx.fillRect(0, 0, w, h);
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  bg.addColorStop(0, 'rgba(0,0,0,0)');
  bg.addColorStop(1, 'rgba(0,0,0,1)');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);
  el.paintCursor.style.left = `${state.ui.hsv.s * 100}%`;
  el.paintCursor.style.top = `${(1 - state.ui.hsv.v) * 100}%`;
}

function setAccentFromHsv(h, s, v) {
  state.ui.hsv = { h, s, v };
  const { r, g, b } = hsvToRgb(h, s, v);
  state.ui[state.ui.activeTarget] = rgbToHex(r, g, b);
  applyUiPreferences();
  renderPaintCanvas();
}

function setAccentFromHex(hex) {
  const norm = hex.startsWith('#') ? hex : `#${hex}`;
  const rgb = hexToRgb(norm);
  if (!rgb) return false;
  state.ui[state.ui.activeTarget] = norm.toLowerCase();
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
      if (saved.accent && hexToRgb(saved.accent)) state.ui.accent = saved.accent;
      if (saved.esposto && hexToRgb(saved.esposto)) state.ui.esposto = saved.esposto;
      if (saved.neg && hexToRgb(saved.neg)) state.ui.neg = saved.neg;
      if (saved.pos && hexToRgb(saved.pos)) state.ui.pos = saved.pos;
    }
  } catch {}
  syncPickerToActiveTarget();
  applyUiPreferences({ persist: false });
}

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
  return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function formatPrice(price) {
  if (price === null || price === undefined || Number.isNaN(Number(price))) return 'N/A';
  return `€ ${Number(price).toFixed(2).replace('.', ',')}`;
}

function getTableName(id) {
  const t = state.tavoli.find((x) => x.id === Number(id));
  return t ? t.nome : `Tavolo ${id}`;
}

function formatLocationShort(p) {
  if (!p.tavolo || !p.lato || !p.posizione) return "Dov'è";
  const side = p.lato === 'interna' ? 'Int' : 'Est';
  return `${getTableName(p.tavolo)} • ${side} ${p.posizione}`;
}

function indexProduct(p) {
  const specText = Object.values(p.specs || {}).join(' ');
  const locText = p.tavolo ? `${getTableName(p.tavolo)} ${p.lato || ''} ${p.posizione || ''}` : '';
  p._search = `${p.titolo} ${p.codice_mw || ''} ${p.ean || ''} ${p.note || ''} ${specText} ${locText}`.toLowerCase();
  p._searchWords = p._search.split(/[^a-z0-9àèéìòù]+/).filter(Boolean);
  p._searchCompact = p._search.replace(/[^a-z0-9]/g, '');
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
    if (state.activeProductId) await saveProductEan(state.activeProductId, ean);
  },
});

function openDialog(id) {
  const dlg = document.getElementById(id);
  if (dlg && !dlg.open) dlg.showModal();
  if (id === 'customizeModal') syncPickerToActiveTarget();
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
  brandSelect.innerHTML = '<option value="">Tutti i marchi</option>' + brands.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join('');
  brandSelect.value = brands.includes(curBrand) ? curBrand : '';

  const ramOrder = ['4 GB', '6 GB', '8 GB', '12 GB', '16 GB', '24 GB', '32 GB', '64 GB'];
  const rams = [...new Set(state.products.map((p) => p.meta.ram).filter(Boolean))].sort((a, b) => ramOrder.indexOf(a) - ramOrder.indexOf(b));
  const ramSelect = document.getElementById('fRam');
  const curRam = ramSelect.value;
  ramSelect.innerHTML = '<option value="">Tutte</option>' + rams.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join('');
  ramSelect.value = rams.includes(curRam) ? curRam : '';

  const ssdOrder = ['64 GB', '128 GB', '256 GB', '512 GB', '1 TB', '2 TB'];
  const ssds = [...new Set(state.products.map((p) => p.meta.ssd).filter(Boolean))].sort((a, b) => ssdOrder.indexOf(a) - ssdOrder.indexOf(b));
  const ssdSelect = document.getElementById('fSsd');
  const curSsd = ssdSelect.value;
  ssdSelect.innerHTML = '<option value="">Tutte</option>' + ssds.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
  ssdSelect.value = ssds.includes(curSsd) ? curSsd : '';

  const tableSelect = document.getElementById('fTable');
  const curTable = tableSelect.value;
  tableSelect.innerHTML = '<option value="">Tutti i tavoli</option><option value="unassigned">Esposti senza tavolo</option>' +
    state.tavoli.map((t) => `<option value="${t.id}">${escapeHtml(t.nome)}</option>`).join('');
  tableSelect.value = curTable;
}

function getFilterContext() {
  const f = state.filters;
  return {
    f,
    terms: f.search.trim().toLowerCase().split(' ').filter(Boolean),
    maxP: f.maxPrice ? Number(f.maxPrice) : null,
  };
}

function getFilteredProducts() {
  const ctx = getFilterContext();
  const f = ctx.f;
  const filtered = state.products.filter((p) => productMatches(p, ctx));
  sortProducts(filtered, f.sort);
  return filtered;
}

function productMatches(p, { f, terms, maxP } = getFilterContext()) {
  if (terms.length && !terms.every((t) => {
    if (t.length === 1) return p._searchWords.some((w) => w.startsWith(t));
    const compact = t.replace(/[^a-z0-9]/g, '');
    return p._search.includes(t) || (compact.length >= 2 && p._searchCompact.includes(compact));
  })) return false;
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
  if (f.table === 'unassigned' && (!p.esposto || p.tavolo)) return false;
  if (f.table && f.table !== 'unassigned' && String(p.tavolo || '') !== f.table) return false;
  if (maxP !== null && (p.prezzo === null || p.prezzo > maxP)) return false;
  return true;
}

function sortProducts(list, sort) {
  list.sort((a, b) => {
    switch (sort) {
      case 'price_asc': return (a.prezzo ?? 999999) - (b.prezzo ?? 999999);
      case 'price_desc': return (b.prezzo ?? -1) - (a.prezzo ?? -1);
      case 'qty_desc': return b.giacenza - a.giacenza;
      case 'qty_asc': return a.giacenza - b.giacenza;
      case 'name_asc': return a.titolo.localeCompare(b.titolo, 'it');
      case 'esposto':
      default:
        if (a.esposto !== b.esposto) return a.esposto ? -1 : 1;
        return a.titolo.localeCompare(b.titolo, 'it');
    }
  });
}

function renderCardHtml(p) {
  const expanded = state.expandedIds.has(p.id);
  const targets = p.meta.targets || [];
  const targetBadges = targets.map((key) => `<span class="badge badge--target">${escapeHtml(TARGET_LABELS[key] || key.toUpperCase())}</span>`).join('');
  const gpuBadge = p.meta.gpu_dedicata ? `<span class="badge badge--gpu">GPU: ${escapeHtml(p.meta.gpu_dedicata)}</span>` : '';
  const pimBadge = p.codice_mw ? `<span class="badge badge--interactive" data-action="copy-pim">PIM: ${escapeHtml(p.codice_mw)}</span>` : '';
  const eanBadge = p.ean
    ? `<span class="badge badge--interactive" data-action="scan-ean">EAN: ${escapeHtml(p.ean)}</span>`
    : `<button type="button" class="badge badge--ean-add" data-action="scan-ean">📷 +EAN</button>`;
  const hwChips = [p.meta.screen, p.meta.ram, p.meta.ssd].filter(Boolean).map((c) => `<span class="badge">${escapeHtml(c)}</span>`).join('');
  const noteBanner = p.note ? `<div class="card__note-banner" data-action="edit-note"><span>📝 ${escapeHtml(p.note)}</span><span>Modifica</span></div>` : '';
  const deltaHtml = p.delta_oggi !== 0 ? `<span class="delta-pill ${p.delta_oggi > 0 ? 'delta-pill--pos' : 'delta-pill--neg'}">${p.delta_oggi > 0 ? '+' : ''}${p.delta_oggi}</span>` : '';
  const hasLoc = Boolean(p.tavolo && p.lato && p.posizione);

  let specsDrawer = '';
  if (expanded) {
    const entries = Object.entries(p.specs || {});
    specsDrawer = `
      <div class="card__specs">
        <div class="spec-grid">${entries.map(([k, v]) => `<div><strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}</div>`).join('')}</div>
        <div class="grid-2">
          <button type="button" class="btn btn--secondary btn--full" data-action="edit-note">📝 Note prodotto</button>
          <button type="button" class="btn btn--danger btn--full" data-action="delete">Elimina</button>
        </div>
      </div>`;
  }

  return `
    <article class="card ${p.esposto ? 'card--esposto' : ''}" data-id="${p.id}">
      <div class="card__top">
        <h2 class="card__title">${escapeHtml(p.titolo)}</h2>
        <button type="button" class="card__price ${p.prezzo === null ? 'card__price--na' : ''}" data-action="edit-price">${formatPrice(p.prezzo)}</button>
      </div>
      <div class="badge-row">${pimBadge}${eanBadge}${gpuBadge}${targetBadges}${hwChips}</div>
      ${noteBanner}
      <div class="mb-8">
        <button type="button" class="where-btn btn--full ${hasLoc ? 'where-btn--assigned' : ''}" data-action="where">
          <span class="where-led"></span>
          <span>📍 ${escapeHtml(formatLocationShort(p))}</span>
        </button>
      </div>
      <div class="card__footer">
        <div class="row">
          <button type="button" class="esposto-pill ${p.esposto ? 'esposto-pill--active' : ''}" data-action="toggle-esposto">${p.esposto ? 'ESPOSTO: SÌ' : 'ESPOSTO: NO'}</button>
          <button type="button" class="btn btn--secondary btn--icon" data-action="edit-note" title="Note">📝</button>
          <button type="button" class="btn btn--secondary btn--icon" data-action="toggle-specs" title="Dettagli">${expanded ? '▲' : '▼'}</button>
        </div>
        <div class="stepper">
          ${deltaHtml}
          <button type="button" class="stepper__btn" data-action="dec">−</button>
          <span class="stepper__val">${p.giacenza}</span>
          <button type="button" class="stepper__btn" data-action="inc">+</button>
        </div>
      </div>
      ${specsDrawer}
    </article>`;
}

function updateStatsSummary(items = getFilteredProducts()) {
  const totalPcs = items.reduce((acc, p) => acc + p.giacenza, 0);
  const esposti = items.filter((p) => p.esposto);
  const onTable = esposti.filter((p) => p.tavolo && p.lato && p.posizione).length;
  const toPlace = esposti.length - onTable;
  const placement = esposti.length ? ` (${onTable} sul tavolo${toPlace ? `, ${toPlace} da posizionare` : ''})` : '';
  el.stats.textContent = `${items.length} modelli • ${totalPcs} pz • ${esposti.length} esposti${placement}`;
}

const MOTIVO_LABELS = { manuale: '', creazione: 'nuovo prodotto' };

async function openMovementsDialog() {
  const box = document.getElementById('movementsList');
  box.innerHTML = '<div class="text-muted text-sm">Caricamento…</div>';
  openDialog('movementsModal');
  try {
    const { movements } = await apiRequest('/api/movements');
    const filterBtn = '<button type="button" class="btn btn--secondary btn--full mb-12" data-movements-filter>Mostra nella lista i prodotti variati oggi</button>';
    if (!movements.length) {
      box.innerHTML = `${filterBtn}<div class="text-muted text-sm">Nessun movimento registrato oggi.</div>`;
      return;
    }
    box.innerHTML = filterBtn + movements.map((m) => {
      const sign = m.delta > 0 ? `+${m.delta}` : String(m.delta);
      const motivo = MOTIVO_LABELS[m.motivo] ?? m.motivo;
      const undo = m.annullabile
        ? `<button type="button" class="btn btn--secondary btn--sm" data-undo-movement="${m.id}">Annulla</button>`
        : '';
      return `<div class="report-row">
        <div><strong>${escapeHtml(m.titolo_snapshot)}</strong><br>
          <span class="text-muted text-sm">${escapeHtml(m.ora)} • ${m.giacenza_prima} → ${m.giacenza_dopo} pz${motivo ? ` • ${escapeHtml(motivo)}` : ''}</span></div>
        <div class="row"><strong>${sign}</strong>${undo}</div>
      </div>`;
    }).join('');
  } catch (err) {
    box.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`;
  }
}

function openPriceDialog(product) {
  state.activeProductId = product.id;
  el.priceProductLabel.textContent = product.titolo;
  el.priceInput.value = product.prezzo !== null ? String(product.prezzo).replace('.', ',') : '';
  openDialog('editPriceModal');
  el.priceInput.focus();
  el.priceInput.select();
}

function updateFilterBadge() {
  const activeCount = [state.filters.target, state.filters.brand, state.filters.ram, state.filters.ssd, state.filters.gpuOnly, state.filters.table, state.filters.maxPrice].filter(Boolean).length;
  el.filterToggleBtn.textContent = activeCount > 0 ? `Filtri (${activeCount})` : 'Filtri';
}

function renderStoreMap(filteredItems) {
  const matchingIds = new Set(filteredItems.map((p) => p.id));
  const hasActiveFilter = Boolean(state.filters.search.trim() || state.filters.quick !== 'all' || state.filters.target || state.filters.brand || state.filters.ram || state.filters.ssd || state.filters.gpuOnly || state.filters.table || state.filters.maxPrice);

  const slotMap = new Map();
  for (const p of state.products) {
    if (p.tavolo && p.lato && p.posizione) {
      slotMap.set(`${p.tavolo}:${p.lato}:${p.posizione}`, p);
    }
  }

  const buildLedsRow = (tableId, side) => {
    let html = `<div class="map-leds-row" title="Fila ${side}">`;
    for (let pos = 1; pos <= 8; pos++) {
      const prod = slotMap.get(`${tableId}:${side}:${pos}`);
      const ledColor = !prod ? '' : (!hasActiveFilter ? 'map-led--blue' : (matchingIds.has(prod.id) ? 'map-led--green' : 'map-led--red'));
      const isSel = state.selectedMapSlot && state.selectedMapSlot.tavolo === tableId && state.selectedMapSlot.lato === side && state.selectedMapSlot.posizione === pos;
      const cls = ['map-led', ledColor, isSel ? 'map-led--selected' : ''].filter(Boolean).join(' ');
      html += `<button type="button" class="${cls}" data-map-slot="${tableId}:${side}:${pos}" aria-label="${escapeHtml(getTableName(tableId))} ${side} ${pos}"></button>`;
    }
    return html + '</div>';
  };

  // UCS Orizzontale: Sinistra = Smart Bar, Destra = Monitor
  // Fila alta: 2 (Professionali), 4 (Gaming), 6 (Scuola e Tempo Libero 2) -> Esterna sopra, Interna sul corridoio
  el.mapRowTop.innerHTML = [2, 4, 6].map((tid) => `
    <div class="map-table">
      ${buildLedsRow(tid, 'esterna')}
      <div class="map-table__name">${escapeHtml(getTableName(tid))}</div>
      ${buildLedsRow(tid, 'interna')}
    </div>`).join('');

  // Fila bassa: 1 (Bancali), 3 (Ultraportabilità), 5 (Scuola e Tempo Libero 1) -> Interna sul corridoio, Esterna sotto
  el.mapRowBottom.innerHTML = [1, 3, 5].map((tid) => `
    <div class="map-table">
      ${buildLedsRow(tid, 'interna')}
      <div class="map-table__name">${escapeHtml(getTableName(tid))}</div>
      ${buildLedsRow(tid, 'esterna')}
    </div>`).join('');

  renderMapInspector();
  requestAnimationFrame(updateMapScrollHints);
}

// Ombre ai bordi e suggerimento "scorri" solo quando la mappa è più larga dello schermo
function updateMapScrollHints() {
  const box = el.mapScroll;
  if (!box) return;
  const maxScroll = box.scrollWidth - box.clientWidth;
  const scrollable = maxScroll > 4;
  el.mapFrame.classList.toggle('store-map-frame--more-left', scrollable && box.scrollLeft > 4);
  el.mapFrame.classList.toggle('store-map-frame--more-right', scrollable && box.scrollLeft < maxScroll - 4);
  el.mapScrollHint.classList.toggle('map-toolbar__hint--hidden', !scrollable);
}

function applyMapZoom(enabled, { persist = false } = {}) {
  el.storeMap.classList.toggle('store-map--zoom', enabled);
  el.mapZoomBtn.setAttribute('aria-pressed', String(enabled));
  el.mapZoomBtn.textContent = enabled ? '🔍 Mappa intera' : '🔍 Lucine grandi';
  if (persist) {
    try {
      localStorage.setItem(MAP_ZOOM_STORAGE_KEY, enabled ? '1' : '0');
    } catch {
      // storage pieno o disabilitato: la preferenza vale solo per questa sessione
    }
  }
  requestAnimationFrame(updateMapScrollHints);
}

function initMapZoom() {
  let enabled = false;
  try {
    enabled = localStorage.getItem(MAP_ZOOM_STORAGE_KEY) === '1';
  } catch {
    enabled = false;
  }
  applyMapZoom(enabled);
}

function renderMapInspector() {
  const s = state.selectedMapSlot;
  if (!s) {
    el.mapInspector.innerHTML = '<div class="text-muted text-sm">Tocca una lucina sulla mappa per vedere o assegnare il PC esposto.</div>';
    return;
  }
  const prod = state.products.find((p) => p.tavolo === s.tavolo && p.lato === s.lato && p.posizione === s.posizione);
  const sideLabel = s.lato === 'interna' ? 'Fila Interna' : 'Fila Esterna';
  const locHeader = `<strong>${escapeHtml(getTableName(s.tavolo))}</strong> • ${sideLabel} • Posizione <strong>${s.posizione}</strong>`;

  if (!prod) {
    el.mapInspector.innerHTML = `
      <div class="row row--between">
        <div class="text-sm">${locHeader}<br><span class="text-muted">Slot libero (lucina spenta)</span></div>
        <button type="button" class="btn btn--sm" id="mapAssignBtn">+ Posiziona PC</button>
      </div>`;
    return;
  }

  // Azioni rapide direttamente dalla mappa: niente più giro dalla lista per vendere o correggere il prezzo
  const delta = prod.delta_oggi ? `<span class="text-sm text-muted">oggi ${prod.delta_oggi > 0 ? '+' : ''}${prod.delta_oggi}</span>` : '';
  el.mapInspector.innerHTML = `
    <div class="mb-8 text-sm">${locHeader}</div>
    <div class="mb-8"><strong>${escapeHtml(prod.titolo)}</strong></div>
    <div class="row row--between mb-8">
      <div class="row">
        <span class="esposto-pill esposto-pill--active">ESPOSTO: SÌ</span>
        <button type="button" class="card__price ${prod.prezzo === null ? 'card__price--na' : ''}" data-inspect-price="${prod.id}">${formatPrice(prod.prezzo)}</button>
      </div>
      <div class="stepper">
        ${delta}
        <button type="button" class="stepper__btn" data-inspect-qty="-1" data-pid="${prod.id}" aria-label="Giacenza meno uno" ${prod.giacenza <= 0 ? 'disabled' : ''}>−</button>
        <span class="stepper__val">${prod.giacenza}</span>
        <button type="button" class="stepper__btn" data-inspect-qty="1" data-pid="${prod.id}" aria-label="Giacenza più uno">+</button>
      </div>
    </div>
    <div class="row">
      <button type="button" class="btn btn--secondary btn--sm" data-inspect-move="${prod.id}">Sposta</button>
      <button type="button" class="btn btn--danger btn--sm" data-inspect-clear="${prod.id}">Spegni (esposto NO)</button>
    </div>`;
}

function renderList() {
  const items = getFilteredProducts();
  updateStatsSummary(items);
  updateFilterBadge();

  if (state.viewMode === 'map') {
    el.mapView.classList.remove('hidden');
    el.list.classList.add('hidden');
    renderStoreMap(items);
    return;
  }

  el.mapView.classList.add('hidden');
  el.list.classList.remove('hidden');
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
    renderList();
    return;
  }
  state.products[idx] = indexed;
  if (state.viewMode === 'map') {
    renderList();
    return;
  }
  const existingNode = el.list.querySelector(`article.card[data-id="${indexed.id}"]`);
  if (!existingNode) {
    renderList();
    return;
  }
  const tpl = document.createElement('template');
  tpl.innerHTML = renderCardHtml(indexed).trim();
  const newNode = tpl.content.firstElementChild;
  existingNode.replaceWith(newNode);
  updateStatsSummary();
  scheduleRemovalIfFilteredOut(newNode, indexed.id);
}

// Un prodotto che dopo la modifica non rispetta più i filtri (es. "Non esposti" e lo metto
// esposto) resta visibile un attimo, attenuato, così si vede cosa è successo; poi sparisce.
const pendingRemovals = new Map();
function scheduleRemovalIfFilteredOut(node, id) {
  clearTimeout(pendingRemovals.get(id));
  pendingRemovals.delete(id);
  const current = state.products.find((p) => p.id === id);
  if (!current || productMatches(current)) return;
  node.classList.add('card--leaving');
  pendingRemovals.set(id, setTimeout(() => {
    pendingRemovals.delete(id);
    const latest = state.products.find((p) => p.id === id);
    if (latest && productMatches(latest)) {
      node.classList.remove('card--leaving');
      return;
    }
    node.remove();
    if (!el.list.querySelector('article.card')) renderList();
  }, 1500));
}

async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // permesso negato o pagina non in primo piano: provo il metodo classico
  }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  area.remove();
  return ok;
}

async function loadProducts() {
  const [prodData, tavData] = await Promise.all([
    apiRequest('/api/products'),
    apiRequest('/api/tavoli').catch(() => ({ tavoli: DEFAULT_TAVOLI })),
  ]);
  if (tavData.tavoli && tavData.tavoli.length) state.tavoli = tavData.tavoli;
  state.products = (prodData.products || []).map(indexProduct);
  populateDynamicFilters();
  renderList();
}

/* ---------- Modal Dov'è & 8 Lucine ---------- */
function renderLocationPicker() {
  const { tavolo, lato, posizione } = state.locDraft;
  document.getElementById('locSideInterna').classList.toggle('tab-btn--active', lato === 'interna');
  document.getElementById('locSideEsterna').classList.toggle('tab-btn--active', lato === 'esterna');
  document.getElementById('locConflictBox').classList.add('hidden');

  const bar = document.getElementById('locLightsBar');
  let html = '';
  let occupantName = '';
  for (let i = 1; i <= 8; i++) {
    const occ = state.products.find((p) => p.id !== state.activeProductId && p.tavolo === tavolo && p.lato === lato && p.posizione === i);
    if (i === posizione && occ) occupantName = occ.titolo;
    const cls = ['led-btn', occ ? 'led-btn--occupied' : '', i === posizione ? 'led-btn--selected' : ''].filter(Boolean).join(' ');
    html += `<button type="button" class="${cls}" data-led-pos="${i}">${i}</button>`;
  }
  bar.innerHTML = html;

  const infoEl = document.getElementById('locSlotInfo');
  infoEl.textContent = occupantName
    ? `⚠️ Slot ${posizione} attualmente occupato da: ${occupantName}`
    : `Slot ${posizione} libero (${getTableName(tavolo)} • Fila ${lato})`;
}

function openLocationModal(productId) {
  const product = state.products.find((p) => p.id === productId);
  if (!product) return;
  state.activeProductId = productId;
  document.getElementById('locProductLabel').textContent = product.titolo;

  const sel = document.getElementById('locTableSelect');
  sel.innerHTML = state.tavoli.map((t) => `<option value="${t.id}">${escapeHtml(t.nome)}</option>`).join('');

  state.locDraft = {
    tavolo: product.tavolo || 2,
    lato: product.lato || 'interna',
    posizione: product.posizione || 1,
  };
  sel.value = String(state.locDraft.tavolo);
  renderLocationPicker();
  openDialog('locationModal');
}

async function submitLocationUpdate(resolution = 'check') {
  if (!state.activeProductId) return;
  const payload = resolution === 'clear'
    ? { tavolo: null, lato: null, posizione: null, resolution: 'replace' }
    : { ...state.locDraft, resolution };

  try {
    const res = await apiRequest(`/api/posizione/${state.activeProductId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (res.conflict) {
      document.getElementById('locConflictText').textContent = `Lo slot è già occupato da "${res.occupant.titolo}". Vuoi scambiare i due PC oppure sostituire ed eliminare la posizione del vecchio?`;
      document.getElementById('locConflictBox').classList.remove('hidden');
      return;
    }
    for (const updated of res.products || []) patchSingleProduct(updated);
    closeDialog('locationModal');
    showToast(resolution === 'clear' ? 'Posizione spenta' : 'Posizione salvata!');
  } catch (err) {
    showToast(err.message);
  }
}

function openAssignSlotModal(slot) {
  state.assignTargetSlot = slot;
  document.getElementById('assignSlotLabel').textContent = `${getTableName(slot.tavolo)} • Fila ${slot.lato} • Posizione ${slot.posizione}`;
  const input = document.getElementById('assignSearchInput');
  input.value = '';
  renderAssignCandidates('');
  openDialog('assignSlotModal');
}

function renderAssignCandidates(query) {
  const q = query.trim().toLowerCase();
  // Prima i PC non ancora posizionati (quelli che di solito si vogliono mettere sul tavolo)
  const matches = state.products
    .filter((p) => !q || p._search.includes(q))
    .sort((a, b) => (Boolean(a.tavolo) - Boolean(b.tavolo)) || a.titolo.localeCompare(b.titolo, 'it'));
  const list = matches.slice(0, ASSIGN_MAX_RESULTS);
  const more = matches.length > list.length
    ? `<div class="text-muted text-sm">Mostrati ${list.length} di ${matches.length}: scrivi qualcosa per restringere.</div>`
    : '';
  document.getElementById('assignCandidatesList').innerHTML = list.map((p) => `
    <button type="button" class="assign-item" data-assign-pid="${p.id}">
      <strong>${escapeHtml(p.titolo)}</strong><br>
      <span class="text-muted text-sm">${formatPrice(p.prezzo)} • ${p.tavolo ? `Attuale: ${escapeHtml(formatLocationShort(p))}` : 'Non posizionato'}</span>
    </button>`).join('') + (matches.length === 0 ? '<div class="text-muted text-sm">Nessun prodotto trovato.</div>' : more);
}

async function saveProductEan(id, ean) {
  try {
    const updated = await apiRequest(`/api/ean/${id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ean }) });
    patchSingleProduct(updated);
    closeDialog('eanScanModal');
    showToast(`EAN ${updated.ean} salvato!`);
  } catch (err) { showToast(err.message); }
}

async function openEanModal(id) {
  const product = state.products.find((p) => p.id === id);
  if (!product) return;
  state.activeProductId = id;
  el.eanProductLabel.textContent = product.titolo;
  el.eanManualInput.value = product.ean || '';
  el.eanCameraBox.classList.add('hidden');
  el.eanScanStatus.classList.add('hidden');
  openDialog('eanScanModal');
  const started = await scanner.startLive();
  el.eanCameraBox.classList.toggle('hidden', !started);
}

async function handleOptimisticQty(product, delta) {
  if (delta < 0 && product.giacenza <= 0) return;
  const snapshot = { ...product };
  patchSingleProduct(indexProduct({ ...product, giacenza: Math.max(0, product.giacenza + delta), delta_oggi: product.delta_oggi + delta }));
  try {
    const confirmed = await apiRequest(`/api/qty/${product.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ delta }) });
    patchSingleProduct(confirmed);
    if (confirmed.movement_id) showToast(`Giacenza ${delta > 0 ? '+1' : '-1'} (${confirmed.giacenza} pz)`, { undoMovementId: confirmed.movement_id });
  } catch (err) { patchSingleProduct(snapshot); showToast(err.message); }
}

async function handleOptimisticEsposto(product) {
  const snapshot = { ...product };
  const nextState = !product.esposto;
  const clearedLoc = nextState ? {} : { tavolo: null, lato: null, posizione: null };
  patchSingleProduct(indexProduct({ ...product, esposto: nextState, ...clearedLoc }));
  try {
    const confirmed = await apiRequest(`/api/esposto/${product.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ esposto: nextState }) });
    patchSingleProduct(confirmed);
    if (!nextState && snapshot.tavolo) showToast('Esposto NO: lucina spenta');
  } catch (err) { patchSingleProduct(snapshot); showToast(err.message); }
}

async function handleCardAction(action, id) {
  const product = state.products.find((p) => p.id === id);
  if (!product) return;
  switch (action) {
    case 'where': openLocationModal(id); break;
    case 'inc': await handleOptimisticQty(product, 1); break;
    case 'dec': await handleOptimisticQty(product, -1); break;
    case 'toggle-esposto': await handleOptimisticEsposto(product); break;
    case 'edit-price': openPriceDialog(product); break;
    case 'edit-note':
      state.activeProductId = id;
      el.noteProductLabel.textContent = product.titolo;
      el.noteTextarea.value = product.note || '';
      openDialog('editNoteModal');
      el.noteTextarea.focus();
      break;
    case 'scan-ean': await openEanModal(id); break;
    case 'copy-pim':
      if (product.codice_mw) {
        showToast(await copyText(product.codice_mw) ? `PIM ${product.codice_mw} copiato` : `Copia non riuscita: PIM ${product.codice_mw}`);
      }
      break;
    case 'toggle-specs':
      if (state.expandedIds.has(id)) state.expandedIds.delete(id);
      else state.expandedIds.add(id);
      patchSingleProduct(product);
      break;
    case 'delete':
      state.activeProductId = id;
      el.deleteProductLabel.textContent = product.titolo;
      openDialog('deleteConfirmModal');
      break;
  }
}

function renderActiveReportTab() {
  const data = state.reportData;
  if (!data) return;
  document.querySelectorAll('[data-report-tab]').forEach((btn) => btn.classList.toggle('tab-btn--active', btn.dataset.reportTab === state.activeReportTab));
  const stale = Number(data.meta.movimenti_giorni_precedenti || 0);
  const staleHtml = stale > 0
    ? `<div class="conflict-box text-sm mb-12">⚠️ Ci sono ${stale} movimenti di giorni precedenti non chiusi: non sono conteggiati qui. Usa "Chiudi giornata" per azzerarli.</div>`
    : '';
  const who = [data.meta.promoter ? `<strong>${escapeHtml(data.meta.promoter)}</strong>` : '', escapeHtml(data.meta.store || '')].filter(Boolean).join(' • ');
  const when = `Data: ${escapeHtml(data.meta.date)}${data.meta.hours ? ` • Orario: ${escapeHtml(data.meta.hours)}` : ''}`;
  const metaHtml = `${staleHtml}<div class="report-meta">${who ? `${who}<br>` : ''}<span class="text-muted">${when}</span></div>`;
  if (state.activeReportTab === 'lenovo' || state.activeReportTab === 'intel') {
    const block = data[state.activeReportTab];
    const itemsHtml = block.items.length
      ? block.items.map((it) => `<div class="report-row"><div><strong>${escapeHtml(it.modello)}</strong><br><span class="text-muted">PIM: ${escapeHtml(it.pim)} • Prezzo: ${escapeHtml(it.prezzo_fmt)}</span></div><strong>Q.tà: ${it.quantita}</strong></div>`).join('')
      : '<div class="text-muted text-sm">Nessuna vendita registrata oggi.</div>';
    el.reportContent.innerHTML = `${metaHtml}<div class="report-group mb-12">${itemsHtml}</div><button type="button" id="copyReportTextBtn" class="btn btn--full">📋 Copia report testo</button>`;
    return;
  }
  const sectionsHtml = data.hp.sections.map((sec) => {
    const rows = sec.items.length
      ? sec.items.map((it) => `<div class="report-row"><div><strong>${escapeHtml(it.modello)}</strong></div><div class="text-sm">${escapeHtml(it.prezzo_fmt)} • <strong>x${it.quantita}</strong></div></div>`).join('')
      : '<div class="text-muted text-sm">Nessun modello venduto</div>';
    const weighted = sec.media_ponderata !== null && sec.media_ponderata !== sec.media_prezzo
      ? `<div class="report-avg"><span>Per pezzo venduto (ponderata)</span><span>${escapeHtml(sec.media_ponderata_fmt)}</span></div>`
      : '';
    const missing = sec.prezzi_mancanti
      ? `<div class="text-muted text-sm">${sec.prezzi_mancanti} modelli senza prezzo esclusi dalla media</div>`
      : '';
    return `<div class="report-group"><div class="report-group__head"><span>${escapeHtml(sec.categoria)}</span><span>${sec.items.length} modelli</span></div>${rows}<div class="report-avg"><span>Media prezzo ${escapeHtml(sec.categoria)}</span><span>${escapeHtml(sec.media_prezzo_fmt)}</span></div>${weighted}${missing}</div>`;
  }).join('');
  el.reportContent.innerHTML = `${metaHtml}${sectionsHtml}<button type="button" id="copyReportTextBtn" class="btn btn--full">📋 Copia report HP</button>`;
}

async function openReportsDialog() {
  openDialog('reportsModal');
  el.reportContent.innerHTML = '<div class="text-muted text-sm">Generazione report in corso...</div>';
  try { state.reportData = await apiRequest('/api/reports'); renderActiveReportTab(); }
  catch (err) { el.reportContent.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`; }
}

async function openBackupDialog() {
  openDialog('backupModal');
  el.backupList.innerHTML = '<div class="text-muted text-sm">Caricamento backup...</div>';
  try {
    const data = await apiRequest('/api/backups');
    const files = data.backups || [];
    el.backupList.innerHTML = files.length
      ? files.map((b) => `<div class="row row--between mb-8"><div class="text-sm"><strong>${escapeHtml(b.name)}</strong><br><span class="text-muted">${escapeHtml(b.size_kb)} KB • ${escapeHtml(b.mtime)}</span></div><a class="btn btn--secondary" href="/api/backups/${encodeURIComponent(b.name)}">Scarica</a></div>`).join('')
      : '<div class="text-muted text-sm">Nessun backup disponibile.</div>';
  } catch (err) { el.backupList.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`; }
}

function openTablesDialog() {
  document.getElementById('tablesInputsList').innerHTML = state.tavoli.map((t) => `
    <div class="mb-8">
      <label class="field-label">Tavolo ${t.id}</label>
      <input type="text" class="input" data-table-id="${t.id}" value="${escapeHtml(t.nome)}" required>
    </div>`).join('');
  openDialog('tablesModal');
}

function bindEvents() {
  el.viewListBtn.addEventListener('click', () => {
    state.viewMode = 'list';
    el.viewListBtn.classList.add('view-switch__btn--active');
    el.viewMapBtn.classList.remove('view-switch__btn--active');
    renderList();
  });
  el.viewMapBtn.addEventListener('click', () => {
    state.viewMode = 'map';
    el.viewMapBtn.classList.add('view-switch__btn--active');
    el.viewListBtn.classList.remove('view-switch__btn--active');
    renderList();
  });

  el.mapZoomBtn.addEventListener('click', () => {
    applyMapZoom(!el.storeMap.classList.contains('store-map--zoom'), { persist: true });
  });
  el.mapScroll.addEventListener('scroll', updateMapScrollHints, { passive: true });
  window.addEventListener('resize', updateMapScrollHints);

  el.mapView.addEventListener('click', (ev) => {
    const led = ev.target.closest('[data-map-slot]');
    if (!led) return;
    const [tid, side, pos] = led.dataset.mapSlot.split(':');
    state.selectedMapSlot = { tavolo: Number(tid), lato: side, posizione: Number(pos) };
    renderList();
  });

  el.mapInspector.addEventListener('click', async (ev) => {
    if (ev.target.id === 'mapAssignBtn' && state.selectedMapSlot) {
      openAssignSlotModal(state.selectedMapSlot);
      return;
    }
    const qtyBtn = ev.target.closest('[data-inspect-qty]');
    if (qtyBtn) {
      const prod = state.products.find((p) => p.id === Number(qtyBtn.dataset.pid));
      if (prod) await handleOptimisticQty(prod, Number(qtyBtn.dataset.inspectQty));
      return;
    }
    const priceId = ev.target.dataset.inspectPrice;
    if (priceId) {
      const prod = state.products.find((p) => p.id === Number(priceId));
      if (prod) openPriceDialog(prod);
      return;
    }
    const moveId = ev.target.dataset.inspectMove;
    if (moveId) { openLocationModal(Number(moveId)); return; }
    const clearId = ev.target.dataset.inspectClear;
    if (clearId) {
      state.activeProductId = Number(clearId);
      await submitLocationUpdate('clear');
    }
  });

  document.getElementById('assignSearchInput').addEventListener('input', (ev) => renderAssignCandidates(ev.target.value));
  document.getElementById('assignCandidatesList').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-assign-pid]');
    if (!btn || !state.assignTargetSlot) return;
    const pid = Number(btn.dataset.assignPid);
    const chosen = state.products.find((p) => p.id === pid);
    // Prima un PC già esposto altrove veniva spostato in silenzio, lasciando un buco sull'altro tavolo
    if (chosen && chosen.tavolo && !window.confirm(`"${chosen.titolo}" è già in ${formatLocationShort(chosen)}.\nSpostarlo qui? La posizione attuale verrà spenta.`)) return;
    state.activeProductId = pid;
    state.locDraft = { ...state.assignTargetSlot };
    closeDialog('assignSlotModal');
    // 'check': se nel frattempo lo slot è stato occupato, compare il conflitto invece di sovrascrivere
    await submitLocationUpdate('check');
  });

  document.getElementById('locTableSelect').addEventListener('change', (ev) => {
    state.locDraft.tavolo = Number(ev.target.value);
    renderLocationPicker();
  });
  document.querySelectorAll('[data-loc-side]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.locDraft.lato = btn.dataset.locSide;
      renderLocationPicker();
    });
  });
  document.getElementById('locLightsBar').addEventListener('click', (ev) => {
    const led = ev.target.closest('[data-led-pos]');
    if (!led) return;
    state.locDraft.posizione = Number(led.dataset.ledPos);
    renderLocationPicker();
  });
  document.getElementById('locSaveBtn').addEventListener('click', () => submitLocationUpdate('check'));
  document.getElementById('locSwapBtn').addEventListener('click', () => submitLocationUpdate('swap'));
  document.getElementById('locReplaceBtn').addEventListener('click', () => submitLocationUpdate('replace'));
  document.getElementById('locClearBtn').addEventListener('click', () => submitLocationUpdate('clear'));

  document.getElementById('tablesForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const items = [...document.querySelectorAll('[data-table-id]')].map((inp) => ({ id: Number(inp.dataset.tableId), nome: inp.value.trim() }));
    try {
      const res = await apiRequest('/api/tavoli', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tavoli: items }) });
      state.tavoli = res.tavoli;
      state.products.forEach(indexProduct);
      populateDynamicFilters();
      closeDialog('tablesModal');
      renderList();
      showToast('Nomi tavoli aggiornati!');
    } catch (err) { showToast(err.message); }
  });

  el.list.addEventListener('click', (ev) => {
    const actionEl = ev.target.closest('[data-action]');
    if (!actionEl) return;
    const cardEl = actionEl.closest('[data-id]');
    if (cardEl) handleCardAction(actionEl.dataset.action, Number(cardEl.dataset.id));
  });

  document.getElementById('movementsList').addEventListener('click', async (ev) => {
    if (ev.target.closest('[data-movements-filter]')) {
      closeDialog('movementsModal');
      state.filters.quick = 'changed';
      document.getElementById('quickFilter').value = 'changed';
      renderList();
      return;
    }
    const btn = ev.target.closest('[data-undo-movement]');
    if (!btn) return;
    btn.disabled = true;
    try {
      const restored = await apiRequest(`/api/undo/${btn.dataset.undoMovement}`, { method: 'POST' });
      patchSingleProduct(restored);
      showToast('Movimento annullato');
      await openMovementsDialog();
    } catch (err) {
      btn.disabled = false;
      showToast(err.message);
    }
  });

  el.toastUndoBtn.addEventListener('click', async () => {
    const mid = state.lastMovementId;
    if (!mid) return;
    el.toast.classList.remove('toast--visible');
    state.lastMovementId = null;
    try {
      const restored = await apiRequest(`/api/undo/${mid}`, { method: 'POST' });
      patchSingleProduct(restored);
      showToast('Movimento annullato');
    } catch (err) { showToast(err.message); }
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.key === '/' && document.activeElement !== el.searchInput && !document.querySelector('dialog[open]')) {
      ev.preventDefault();
      el.searchInput.focus();
    }
  });

  el.searchInput.addEventListener('input', (ev) => { state.filters.search = ev.target.value; renderList(); });

  const filterBindings = [['sortSelect', 'sort'], ['quickFilter', 'quick'], ['fTarget', 'target'], ['fBrand', 'brand'], ['fRam', 'ram'], ['fSsd', 'ssd'], ['fGpu', 'gpuOnly'], ['fTable', 'table'], ['fMaxPrice', 'maxPrice']];
  for (const [domId, key] of filterBindings) {
    const node = document.getElementById(domId);
    node.addEventListener(node.tagName === 'INPUT' ? 'input' : 'change', (ev) => { state.filters[key] = ev.target.value; renderList(); });
  }

  document.getElementById('resetFiltersBtn').addEventListener('click', () => {
    Object.assign(state.filters, { search: '', sort: 'esposto', quick: 'all', target: '', brand: '', ram: '', ssd: '', gpuOnly: '', table: '', maxPrice: '' });
    el.searchInput.value = '';
    for (const [domId, key] of filterBindings) document.getElementById(domId).value = state.filters[key];
    renderList();
  });

  el.filterToggleBtn.addEventListener('click', () => el.filterDrawer.classList.toggle('hidden'));

  const menuBtn = document.getElementById('menuToggleBtn');
  menuBtn.addEventListener('click', (ev) => { ev.stopPropagation(); el.menuDropdown.classList.toggle('hidden'); });
  document.addEventListener('click', (ev) => { if (!el.menuDropdown.contains(ev.target) && ev.target !== menuBtn) el.menuDropdown.classList.add('hidden'); });

  el.menuDropdown.addEventListener('click', async (ev) => {
    const item = ev.target.closest('[data-menu]');
    if (!item) return;
    el.menuDropdown.classList.add('hidden');
    switch (item.dataset.menu) {
      case 'add-product': openDialog('addProductModal'); break;
      case 'import-csv': openDialog('importCsvModal'); break;
      case 'reports': await openReportsDialog(); break;
      case 'movements': await openMovementsDialog(); break;
      case 'tables': openTablesDialog(); break;
      case 'customize': openDialog('customizeModal'); break;
      case 'backups': await openBackupDialog(); break;
      case 'close-day': openDialog('closeDayModal'); break;
      case 'logout': await apiRequest('/api/logout', { method: 'POST' }); window.location.href = '/login'; break;
      case 'logout-all':
        if (!window.confirm('Disconnettere TUTTI i dispositivi, compreso questo? Servirà di nuovo la password su ognuno (utile se un telefono è stato perso).')) break;
        try {
          await apiRequest('/api/logout-all', { method: 'POST' });
          window.location.href = '/login';
        } catch (err) { showToast(err.message); }
        break;
    }
  });

  document.getElementById('reportsModal').addEventListener('click', async (ev) => {
    const tabBtn = ev.target.closest('[data-report-tab]');
    if (tabBtn) { state.activeReportTab = tabBtn.dataset.reportTab; renderActiveReportTab(); return; }
    if (ev.target.id === 'copyReportTextBtn' && state.reportData) {
      const ok = await copyText(state.reportData[state.activeReportTab].text);
      showToast(ok ? 'Report copiato negli appunti!' : 'Copia non riuscita: seleziona il testo e copialo a mano');
    }
  });

  el.themeToggleBtn.addEventListener('click', () => { state.ui.theme = state.ui.theme === 'dark' ? 'light' : 'dark'; applyUiPreferences(); });
  let pickingColor = false;
  const pickAtEvent = (ev) => {
    const rect = el.paintBox.getBoundingClientRect();
    const cx = ev.touches ? ev.touches[0].clientX : ev.clientX;
    const cy = ev.touches ? ev.touches[0].clientY : ev.clientY;
    setAccentFromHsv(state.ui.hsv.h, Math.max(0, Math.min(1, (cx - rect.left) / rect.width)), Math.max(0, Math.min(1, 1 - (cy - rect.top) / rect.height)));
  };
  el.paintBox.addEventListener('pointerdown', (ev) => { pickingColor = true; el.paintBox.setPointerCapture(ev.pointerId); pickAtEvent(ev); });
  el.paintBox.addEventListener('pointermove', (ev) => { if (pickingColor) pickAtEvent(ev); });
  el.paintBox.addEventListener('pointerup', () => { pickingColor = false; });
  el.paintHue.addEventListener('input', (ev) => setAccentFromHsv(Number(ev.target.value), state.ui.hsv.s, state.ui.hsv.v));
  document.querySelectorAll('[data-color-target]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.ui.activeTarget = btn.dataset.colorTarget;
      syncPickerToActiveTarget();
    });
  });
  document.getElementById('resetColorsBtn')?.addEventListener('click', () => {
    Object.assign(state.ui, { accent: '#38bdf8', esposto: '#34d399', neg: '#f472b6', pos: '#c084fc' });
    syncPickerToActiveTarget();
    applyUiPreferences();
    showToast('Colori ripristinati');
  });
  el.paintHexInput.addEventListener('input', (ev) => setAccentFromHex(ev.target.value.trim()));
  document.querySelectorAll('[data-preset-hex]').forEach((btn) => btn.addEventListener('click', () => setAccentFromHex(btn.dataset.presetHex)));

  document.querySelectorAll('[data-close-dialog]').forEach((btn) => btn.addEventListener('click', () => closeDialog(btn.dataset.closeDialog)));
  document.querySelectorAll('dialog.sheet-dialog').forEach((dlg) => {
    dlg.addEventListener('click', (ev) => { if (ev.target === dlg) closeDialog(dlg.id); });
    dlg.addEventListener('close', () => { if (dlg.id === 'eanScanModal') scanner.stop(); });
  });

  document.getElementById('eanManualForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (state.activeProductId) await saveProductEan(state.activeProductId, el.eanManualInput.value.trim());
  });
  const photoInput = document.getElementById('eanPhotoInput');
  document.getElementById('eanPhotoTrigger').addEventListener('click', () => photoInput.click());
  photoInput.addEventListener('change', async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = '';
    if (file) await scanner.decodeImageFile(file);
  });

  document.getElementById('editPriceForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/price/${state.activeProductId}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prezzo: el.priceInput.value.trim() }) });
      patchSingleProduct(updated); closeDialog('editPriceModal'); showToast('Prezzo aggiornato');
    } catch (err) { showToast(err.message); }
  });
  document.getElementById('clearPriceBtn').addEventListener('click', async () => {
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/price/${state.activeProductId}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prezzo: '' }) });
      patchSingleProduct(updated); closeDialog('editPriceModal'); showToast('Prezzo impostato su N/A');
    } catch (err) { showToast(err.message); }
  });

  document.getElementById('editNoteForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/note/${state.activeProductId}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note: el.noteTextarea.value }) });
      patchSingleProduct(updated); closeDialog('editNoteModal'); showToast('Nota salvata');
    } catch (err) { showToast(err.message); }
  });

  document.getElementById('confirmDeleteBtn').addEventListener('click', async () => {
    const id = state.activeProductId;
    if (!id) return;
    try {
      await apiRequest(`/api/products/${id}`, { method: 'DELETE' });
      state.products = state.products.filter((p) => p.id !== id);
      state.expandedIds.delete(id);
      populateDynamicFilters();
      closeDialog('deleteConfirmModal'); renderList(); showToast('Prodotto eliminato');
    } catch (err) { showToast(err.message); }
  });

  document.getElementById('addProductForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      const created = await apiRequest('/api/products', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(new FormData(ev.target).entries())) });
      patchSingleProduct(created); ev.target.reset(); closeDialog('addProductModal'); showToast('Prodotto aggiunto');
    } catch (err) { showToast(err.message); }
  });

  document.getElementById('importCsvForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fi = document.getElementById('csvFileInput');
    if (!fi.files || !fi.files[0]) return;
    if (fi.files[0].size > MAX_CSV_BYTES) {
      showToast(`File CSV troppo grande (max ${MAX_CSV_BYTES / (1024 * 1024)} MB)`);
      return;
    }
    const fd = new FormData();
    fd.append('file', fi.files[0]);
    try {
      const res = await apiRequest('/api/import-csv', { method: 'POST', body: fd });
      await loadProducts(); ev.target.reset(); closeDialog('importCsvModal');
      let msg = `Importati: ${res.inseriti} nuovi, ${res.aggiornati} aggiornati`;
      if (res.errori) {
        msg += ` • ${res.errori} righe scartate (${(res.dettagli_errori || [])[0] || 'vedi console'})`;
        console.warn('Import CSV: righe scartate', res.dettagli_errori);
      }
      showToast(msg);
    } catch (err) { showToast(err.message); }
  });

  document.getElementById('closeDayForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await apiRequest('/api/close-day', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pin: document.getElementById('closeDayPin').value.trim() }) });
      ev.target.reset(); closeDialog('closeDayModal'); await loadProducts();
      showToast('Backup salvato e contatori azzerati!');
    } catch (err) { showToast(err.message); }
  });
}

function renderLoadError(err) {
  const message = err && err.message ? err.message : 'Errore sconosciuto';
  el.stats.textContent = 'Inventario non caricato';
  el.mapView.classList.add('hidden');
  el.list.classList.remove('hidden');
  el.list.innerHTML = `
    <div class="card">
      <p class="text-amber text-sm mb-12">Impossibile caricare l'inventario: ${escapeHtml(message)}</p>
      <button type="button" id="reloadAppBtn" class="btn btn--full">Ricarica pagina</button>
    </div>`;
  document.getElementById('reloadAppBtn').addEventListener('click', () => window.location.reload());
  showToast(message);
}

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).then((reg) => reg.update()).catch(() => {});
}

initUiPreferences();
initMapZoom();
bindEvents();
loadProducts().catch(renderLoadError);
