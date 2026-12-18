// Mappa del reparto: lucine, zoom, inspector, posizionamento e assegnazione.
import { apiRequest } from './api.js?v=6.2.0';
import { patchSingleProduct } from './list.js?v=6.2.0';
import { ASSIGN_MAX_RESULTS, MAP_ZOOM_STORAGE_KEY, el, state } from './state.js?v=6.2.0';
import { closeDialog, escapeHtml, formatLocationShort, formatPrice, getTableName, openDialog, showToast } from './ui.js?v=6.2.0';

export function renderStoreMap(filteredItems) {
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
export function updateMapScrollHints() {
  const box = el.mapScroll;
  if (!box) return;
  const maxScroll = box.scrollWidth - box.clientWidth;
  const scrollable = maxScroll > 4;
  el.mapFrame.classList.toggle('store-map-frame--more-left', scrollable && box.scrollLeft > 4);
  el.mapFrame.classList.toggle('store-map-frame--more-right', scrollable && box.scrollLeft < maxScroll - 4);
  el.mapScrollHint.classList.toggle('map-toolbar__hint--hidden', !scrollable);
}

export function applyMapZoom(enabled, { persist = false } = {}) {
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

export function initMapZoom() {
  let enabled = false;
  try {
    enabled = localStorage.getItem(MAP_ZOOM_STORAGE_KEY) === '1';
  } catch {
    enabled = false;
  }
  applyMapZoom(enabled);
}

export function renderMapInspector() {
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

export function renderLocationPicker() {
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

export function openLocationModal(productId) {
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

export async function submitLocationUpdate(resolution = 'check') {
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

export function openAssignSlotModal(slot) {
  state.assignTargetSlot = slot;
  document.getElementById('assignSlotLabel').textContent = `${getTableName(slot.tavolo)} • Fila ${slot.lato} • Posizione ${slot.posizione}`;
  const input = document.getElementById('assignSearchInput');
  input.value = '';
  renderAssignCandidates('');
  openDialog('assignSlotModal');
}

export function renderAssignCandidates(query) {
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
