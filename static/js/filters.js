// Filtri, ordinamento e statistiche della lista prodotti.
import { el, state } from './state.js?v=6.1.4';
import { escapeHtml } from './ui.js?v=6.1.4';

export function populateDynamicFilters() {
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

export function getFilterContext() {
  const f = state.filters;
  return {
    f,
    terms: f.search.trim().toLowerCase().split(' ').filter(Boolean),
    maxP: f.maxPrice ? Number(f.maxPrice) : null,
  };
}

export function getFilteredProducts() {
  const ctx = getFilterContext();
  const f = ctx.f;
  const filtered = state.products.filter((p) => productMatches(p, ctx));
  sortProducts(filtered, f.sort);
  return filtered;
}

export function productMatches(p, { f, terms, maxP } = getFilterContext()) {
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

export function sortProducts(list, sort) {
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

export function updateStatsSummary(items = getFilteredProducts()) {
  const totalPcs = items.reduce((acc, p) => acc + p.giacenza, 0);
  const esposti = items.filter((p) => p.esposto);
  const onTable = esposti.filter((p) => p.tavolo && p.lato && p.posizione).length;
  const toPlace = esposti.length - onTable;
  const placement = esposti.length ? ` (${onTable} sul tavolo${toPlace ? `, ${toPlace} da posizionare` : ''})` : '';
  el.stats.textContent = `${items.length} modelli • ${totalPcs} pz • ${esposti.length} esposti${placement}`;
}

export function updateFilterBadge() {
  const activeCount = [state.filters.target, state.filters.brand, state.filters.ram, state.filters.ssd, state.filters.gpuOnly, state.filters.table, state.filters.maxPrice].filter(Boolean).length;
  el.filterToggleBtn.textContent = activeCount > 0 ? `Filtri (${activeCount})` : 'Filtri';
}
