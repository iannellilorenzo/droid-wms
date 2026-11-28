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
  eanProductId: null,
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
  filterDrawer: document.getElementById('filterDrawer'),
  filterToggleBtn: document.getElementById('filterToggleBtn'),
  menuDropdown: document.getElementById('menuDropdown'),
  toast: document.getElementById('toast'),
  eanProductLabel: document.getElementById('eanProductLabel'),
  eanCameraBox: document.getElementById('eanCameraBox'),
  eanScanStatus: document.getElementById('eanScanStatus'),
  eanManualInput: document.getElementById('eanManualInput'),
  backupList: document.getElementById('backupList'),
};

let toastTimer = null;
function showToast(message) {
  el.toast.textContent = message;
  el.toast.classList.add('toast--visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.remove('toast--visible'), 2600);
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
    if (state.eanProductId) {
      await saveProductEan(state.eanProductId, ean);
    }
  },
});

function openSheet(id) {
  document.getElementById(id).classList.remove('hidden');
}

function closeSheet(id) {
  if (id === 'eanScanModal') scanner.stop();
  document.getElementById(id).classList.add('hidden');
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

function renderList() {
  const items = getFilteredProducts();
  const totalPcs = items.reduce((acc, p) => acc + p.giacenza, 0);
  const espostiCount = items.filter((p) => p.esposto).length;

  el.stats.textContent = `${items.length} modelli • ${totalPcs} pz totali • ${espostiCount} esposti`;
  updateFilterBadge();

  if (items.length === 0) {
    el.list.innerHTML = '<div class="card text-muted text-sm">Nessun prodotto corrisponde ai filtri attivi.</div>';
    return;
  }

  el.list.innerHTML = items.map(renderCardHtml).join('');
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

function upsertLocalProduct(updated) {
  const indexed = indexProduct(updated);
  const idx = state.products.findIndex((p) => p.id === indexed.id);
  if (idx >= 0) {
    state.products[idx] = indexed;
  } else {
    state.products.unshift(indexed);
  }
  populateDynamicFilters();
  renderList();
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
    upsertLocalProduct(updated);
    closeSheet('eanScanModal');
    showToast(`EAN ${updated.ean} salvato!`);
  } catch (err) {
    showToast(err.message);
  }
}

async function openEanModal(id) {
  const product = state.products.find((p) => p.id === id);
  if (!product) return;

  state.eanProductId = id;
  el.eanProductLabel.textContent = product.titolo;
  el.eanManualInput.value = product.ean || '';
  el.eanCameraBox.classList.add('hidden');
  el.eanScanStatus.classList.add('hidden');
  openSheet('eanScanModal');

  const started = await scanner.startLive();
  el.eanCameraBox.classList.toggle('hidden', !started);
}

async function handleCardAction(action, id) {
  const product = state.products.find((p) => p.id === id);
  if (!product) return;

  try {
    switch (action) {
      case 'inc':
      case 'dec': {
        const delta = action === 'inc' ? 1 : -1;
        const updated = await apiRequest(`/api/qty/${id}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ delta }),
        });
        upsertLocalProduct(updated);
        break;
      }
      case 'toggle-esposto': {
        const updated = await apiRequest(`/api/esposto/${id}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ esposto: !product.esposto }),
        });
        upsertLocalProduct(updated);
        break;
      }
      case 'edit-price': {
        const current = product.prezzo !== null ? String(product.prezzo) : '';
        const next = window.prompt(`Nuovo prezzo per ${product.titolo} (lascia vuoto per N/A):`, current);
        if (next === null) return;
        const updated = await apiRequest(`/api/price/${id}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ prezzo: next.trim() }),
        });
        upsertLocalProduct(updated);
        showToast('Prezzo aggiornato');
        break;
      }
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
        renderList();
        break;
      case 'delete':
        if (!window.confirm(`Eliminare definitivamente "${product.titolo}"?`)) return;
        await apiRequest(`/api/products/${id}`, { method: 'DELETE' });
        state.products = state.products.filter((p) => p.id !== id);
        renderList();
        showToast('Prodotto eliminato');
        break;
    }
  } catch (err) {
    showToast(err.message);
  }
}

async function openBackupSheet() {
  openSheet('backupModal');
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
  // Event delegation sulle card
  el.list.addEventListener('click', (ev) => {
    const actionEl = ev.target.closest('[data-action]');
    if (!actionEl) return;
    const cardEl = actionEl.closest('[data-id]');
    if (!cardEl) return;
    handleCardAction(actionEl.dataset.action, Number(cardEl.dataset.id));
  });

  // Filtri e ricerca
  document.getElementById('searchInput').addEventListener('input', (ev) => {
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
    document.getElementById('searchInput').value = '';
    for (const [domId, key] of filterBindings) {
      document.getElementById(domId).value = state.filters[key];
    }
    renderList();
  });

  el.filterToggleBtn.addEventListener('click', () => {
    el.filterDrawer.classList.toggle('hidden');
  });

  // Menu principale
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
        openSheet('addProductModal');
        break;
      case 'import-csv':
        openSheet('importCsvModal');
        break;
      case 'backups':
        await openBackupSheet();
        break;
      case 'close-day':
        openSheet('closeDayModal');
        break;
      case 'logout':
        await apiRequest('/api/logout', { method: 'POST' });
        window.location.href = '/login';
        break;
    }
  });

  // Chiusura modali
  document.querySelectorAll('[data-close-sheet]').forEach((btn) => {
    btn.addEventListener('click', () => closeSheet(btn.dataset.closeSheet));
  });

  document.querySelectorAll('.sheet-backdrop').forEach((backdrop) => {
    backdrop.addEventListener('click', (ev) => {
      if (ev.target === backdrop) closeSheet(backdrop.id);
    });
  });

  // Scanner manuale & foto
  document.getElementById('eanManualForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!state.eanProductId) return;
    await saveProductEan(state.eanProductId, el.eanManualInput.value.trim());
  });

  const photoInput = document.getElementById('eanPhotoInput');
  document.getElementById('eanPhotoTrigger').addEventListener('click', () => photoInput.click());
  photoInput.addEventListener('change', async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = '';
    if (file) await scanner.decodeImageFile(file);
  });

  // Nuovo prodotto
  document.getElementById('addProductForm').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const payload = Object.fromEntries(fd.entries());
    try {
      const created = await apiRequest('/api/products', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      upsertLocalProduct(created);
      ev.target.reset();
      closeSheet('addProductModal');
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
      closeSheet('importCsvModal');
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
      closeSheet('closeDayModal');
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
