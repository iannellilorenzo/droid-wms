import { apiRequest } from './api.js';
import { BarcodeScanner } from './scanner.js';

const TARGET_LABELS = {
  lenovo: 'TARGET LENOVO',
  hp: 'TARGET HP',
  intel: 'TARGET INTEL 3ª',
};

const state = {
  products: [],
  expandedIds: new Set(),
  activeProductId: null,
  lastMovementId: null,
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
  deleteProductLabel: document.getElementById('deleteProductLabel'),
  backupList: document.getElementById('backupList'),
  movementsList: document.getElementById('movementsList'),
};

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
  return `€ ${Number(price).toFixed(2).replace('.', ',')}`;
}

function indexProduct(p) {
  const specText = Object.values(p.specs || {}).join(' ');
  p._search = `${p.titolo} ${p.codice_mw || ''} ${p.ean || ''} ${specText}`.toLowerCase();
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
}

function closeDialog(id) {
  if (id === 'eanScanModal') scanner.stop();
  const dlg = document.getElementById(id);
  if (dlg && dlg.open) dlg.close();
}

function populateDynamicFilters() {
  const brands = [...new Set(state.products.map((p) => p.meta.marchio).filter(Boolean))].sort();
  const brandSelect = document.getElementById('fBrand');
  const current = brandSelect.value;
  brandSelect.innerHTML = '<option value="">Tutti i marchi</option>' +
    brands.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join('');
  brandSelect.value = brands.includes(current) ? current : '';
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
    if (f.target && f.target !== 'all_target' && !targets.includes(f.target)) return false;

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
    ? `<span class="badge badge--gpu">${escapeHtml(p.meta.gpu_dedicata)}</span>`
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
        <button type="button" class="btn btn--danger btn--full" data-action="delete">Elimina prodotto</button>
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
        ${eanBadge}
        ${gpuBadge}
        ${targetBadges}
        ${hwChips}
      </div>

      <div class="card__footer">
        <div class="row">
          <button type="button" class="esposto-pill ${p.esposto ? 'esposto-pill--active' : ''}" data-action="toggle-esposto">
            ${p.esposto ? 'ESPOSTO: SÌ' : 'ESPOSTO: NO'}
          </button>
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
  el.stats.textContent = `${items.length} modelli • ${totalPcs} pz totali • ${espostiCount} esposti`;
}

function updateFilterBadge() {
  const activeCount = [
    state.filters.target,
    state.filters.brand,
    state.filters.ram,
    state.filters.ssd,
    state.filters.gpuOnly,
    state.filters.maxPrice,
  ].filter(Boolean).length;
  el.filterToggleBtn.textContent = activeCount > 0 ? `Filtri (${activeCount})` : 'Filtri';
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

// Surgical DOM patch: aggiorna solo la card modificata senza ricostruire la lista né alterare lo scroll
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
  const existingNode = el.list.querySelector(`article.card[data-id="${indexed.id}"]`);
  if (!existingNode) {
    renderList();
    return;
  }

  const tpl = document.createElement('template');
  tpl.innerHTML = renderCardHtml(indexed).trim();
  existingNode.replaceWith(tpl.content.firstElementChild);
  updateStatsSummary();
}

async function loadProducts() {
  const data = await apiRequest('/api/products');
  state.products = (data.products || []).map(indexProduct);
  populateDynamicFilters();
  renderList();
}

async function saveProductEan(id, ean) {
  try {
    const updated = await apiRequest(`/api/ean/${id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ean }),
    });
    patchSingleProduct(updated);
    closeDialog('eanScanModal');
    showToast(`EAN ${updated.ean} salvato!`);
  } catch (err) {
    showToast(err.message);
  }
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
  const optimistic = indexProduct({
    ...product,
    giacenza: Math.max(0, product.giacenza + delta),
    delta_oggi: product.delta_oggi + delta,
  });
  patchSingleProduct(optimistic);

  try {
    const confirmed = await apiRequest(`/api/qty/${product.id}`, {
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
    const confirmed = await apiRequest(`/api/esposto/${product.id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ esposto: nextState }),
    });
    patchSingleProduct(confirmed);
  } catch (err) {
    patchSingleProduct(snapshot);
    showToast(err.message);
  }
}

async function handleCardAction(action, id) {
  const product = state.products.find((p) => p.id === id);
  if (!product) return;

  switch (action) {
    case 'inc':
      await handleOptimisticQty(product, 1);
      break;
    case 'dec':
      await handleOptimisticQty(product, -1);
      break;
    case 'toggle-esposto':
      await handleOptimisticEsposto(product);
      break;
    case 'edit-price':
      state.activeProductId = id;
      el.priceProductLabel.textContent = product.titolo;
      el.priceInput.value = product.prezzo !== null ? String(product.prezzo).replace('.', ',') : '';
      openDialog('editPriceModal');
      el.priceInput.focus();
      el.priceInput.select();
      break;
    case 'scan-ean':
      await openEanModal(id);
      break;
    case 'copy-pim':
      if (navigator.clipboard && product.codice_mw) {
        await navigator.clipboard.writeText(product.codice_mw);
        showToast(`PIM ${product.codice_mw} copiato`);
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
              <span class="text-muted">${escapeHtml(m.ora || '')} • ${m.giacenza_prima} → ${m.giacenza_dopo} pz</span>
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
    el.backupList.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`;
  }
}

function bindEvents() {
  el.list.addEventListener('click', (ev) => {
    const actionEl = ev.target.closest('[data-action]');
    if (!actionEl) return;
    const cardEl = actionEl.closest('[data-id]');
    if (!cardEl) return;
    handleCardAction(actionEl.dataset.action, Number(cardEl.dataset.id));
  });

  // Undo movimento dal toast
  el.toastUndoBtn.addEventListener('click', async () => {
    const mid = state.lastMovementId;
    if (!mid) return;
    el.toast.classList.remove('toast--visible');
    state.lastMovementId = null;
    try {
      const restored = await apiRequest(`/api/undo/${mid}`, { method: 'POST' });
      patchSingleProduct(restored);
      showToast('Movimento annullato');
    } catch (err) {
      showToast(err.message);
    }
  });

  // Shortcut '/' per ricerca rapida da desktop/tastiera
  document.addEventListener('keydown', (ev) => {
    if (ev.key === '/' && document.activeElement !== el.searchInput && !document.querySelector('dialog[open]')) {
      ev.preventDefault();
      el.searchInput.focus();
    }
  });

  el.searchInput.addEventListener('input', (ev) => {
    state.filters.search = ev.target.value;
    renderList();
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
      renderList();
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
    renderList();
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
      case 'movements':
        await openMovementsDialog();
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

  // Chiusura <dialog> nativi (pulsante ✕ o click sul backdrop)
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

  // Form EAN manuale & foto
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

  // Form modifica prezzo
  document.getElementById('editPriceForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/price/${state.activeProductId}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prezzo: el.priceInput.value.trim() }),
      });
      patchSingleProduct(updated);
      closeDialog('editPriceModal');
      showToast('Prezzo aggiornato');
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById('clearPriceBtn').addEventListener('click', async () => {
    if (!state.activeProductId) return;
    try {
      const updated = await apiRequest(`/api/price/${state.activeProductId}`, {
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

  // Conferma eliminazione
  document.getElementById('confirmDeleteBtn').addEventListener('click', async () => {
    const id = state.activeProductId;
    if (!id) return;
    try {
      await apiRequest(`/api/products/${id}`, { method: 'DELETE' });
      state.products = state.products.filter((p) => p.id !== id);
      closeDialog('deleteConfirmModal');
      renderList();
      showToast('Prodotto eliminato');
    } catch (err) {
      showToast(err.message);
    }
  });

  // Nuovo prodotto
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
      showToast(`Importati: ${res.inseriti} nuovi, ${res.aggiornati} aggiornati`);
    } catch (err) {
      showToast(err.message);
    }
  });

  // Chiusura giornata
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

bindEvents();
loadProducts().catch((err) => showToast(err.message));
