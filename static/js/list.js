// Lista prodotti: rendering delle card, patch mirate, azioni ottimistiche, caricamento.
import { apiRequest } from './api.js?v=6.3.0';
import { openPriceDialog } from './dialogs.js?v=6.3.0';
import { openEanModal } from './ean.js?v=6.3.0';
import { clearFilters, getFilteredProducts, hasActiveFilters, populateDynamicFilters, productMatches, updateFilterBadge, updateStatsSummary } from './filters.js?v=6.3.0';
import { openLocationModal, renderStoreMap } from './map.js?v=6.3.0';
import { DEFAULT_TAVOLI, TARGET_LABELS, el, state } from './state.js?v=6.3.0';
import { copyText, escapeHtml, formatLocationShort, formatPrice, indexProduct, openDialog, showToast } from './ui.js?v=6.3.0';

export function renderCardHtml(p) {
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
  const noteChip = p.note ? '' : '<button type="button" class="badge badge--interactive" data-action="edit-note">📝 +Nota</button>';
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
      <div class="badge-row">${pimBadge}${eanBadge}${gpuBadge}${targetBadges}${hwChips}${noteChip}</div>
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
          <button type="button" class="btn btn--secondary btn--icon" data-action="toggle-specs" title="Dettagli" aria-label="Dettagli" aria-expanded="${expanded}">${expanded ? '▲' : '▼'}</button>
        </div>
        <div class="stepper">
          ${deltaHtml}
          <button type="button" class="stepper__btn" data-action="dec" aria-label="Giacenza meno uno" ${p.giacenza <= 0 ? 'disabled' : ''}>−</button>
          <span class="stepper__val">${p.giacenza}</span>
          <button type="button" class="stepper__btn" data-action="inc" aria-label="Giacenza più uno">+</button>
        </div>
      </div>
      ${specsDrawer}
    </article>`;
}

export function renderList() {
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
    el.list.innerHTML = renderEmptyHtml();
    return;
  }
  el.list.innerHTML = items.map(renderCardHtml).join('');
}

// Lista vuota: invece di un vicolo cieco, le due cose che servono in quel momento
function renderEmptyHtml() {
  const query = state.filters.search.trim();
  const reset = hasActiveFilters() ? '<button type="button" class="btn btn--secondary" data-empty-action="reset">✕ Azzera filtri</button>' : '';
  return `
    <div class="empty">
      <p class="empty__title">${query ? `Nessun risultato per “${escapeHtml(query)}”` : 'Nessun prodotto da mostrare'}</p>
      <p class="text-muted text-sm mb-12">Prova ad azzerare i filtri oppure, se il prodotto non esiste ancora, aggiungilo.</p>
      <div class="empty__actions">${reset}<button type="button" class="btn" data-empty-action="add">+ Nuovo prodotto</button></div>
    </div>`;
}

export function setViewMode(mode) {
  state.viewMode = mode;
  el.viewListBtn.classList.toggle('view-switch__btn--active', mode === 'list');
  el.viewMapBtn.classList.toggle('view-switch__btn--active', mode === 'map');
  renderList();
}

// Porta alla card di un prodotto, anche se i filtri attivi la nasconderebbero
export function showProductInList(id) {
  const product = state.products.find((p) => p.id === id);
  if (!product) return;
  if (!productMatches(product)) clearFilters();
  setViewMode('list');
  const card = el.list.querySelector(`article.card[data-id="${id}"]`);
  if (!card) return;
  card.scrollIntoView({ block: 'center' });
  card.classList.add('card--flash');
  card.addEventListener('animationend', () => card.classList.remove('card--flash'), { once: true });
}

export function patchSingleProduct(updated) {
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
export const pendingRemovals = new Map();
export function scheduleRemovalIfFilteredOut(node, id) {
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

export async function loadProducts() {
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
export async function handleOptimisticQty(product, delta) {
  if (delta < 0 && product.giacenza <= 0) return;
  const snapshot = { ...product };
  patchSingleProduct(indexProduct({ ...product, giacenza: Math.max(0, product.giacenza + delta), delta_oggi: product.delta_oggi + delta }));
  try {
    const confirmed = await apiRequest(`/api/qty/${product.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ delta }) });
    patchSingleProduct(confirmed);
    if (confirmed.movement_id) showToast(`Giacenza ${delta > 0 ? '+1' : '-1'} (${confirmed.giacenza} pz)`, { undoMovementId: confirmed.movement_id });
  } catch (err) { patchSingleProduct(snapshot); showToast(err.message); }
}

export async function handleOptimisticEsposto(product) {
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

export async function handleCardAction(action, id) {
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

export function renderLoadError(err) {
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
