import { apiRequest } from './api.js?v=6.3.0';
import { openBackupDialog, openMovementsDialog, openPriceDialog, openReportsDialog, openTablesDialog, renderActiveReportTab } from './dialogs.js?v=6.3.0';
import { scanner, submitEan } from './ean.js?v=6.3.0';
import { FILTER_FIELDS, clearFilter, clearFilters, getFilteredProducts, populateDynamicFilters, setFilter } from './filters.js?v=6.3.0';
import { handleCardAction, handleOptimisticQty, loadProducts, patchSingleProduct, renderList, renderLoadError, setViewMode } from './list.js?v=6.3.0';
import { applyMapZoom, initMapZoom, openAssignSlotModal, openLocationModal, renderAssignCandidates, renderLocationPicker, submitLocationUpdate, updateMapScrollHints } from './map.js?v=6.3.0';
import { bindNewProductForm, openNewProductDialog } from './new-product.js?v=6.3.0';
import { MAX_CSV_BYTES, el, state } from './state.js?v=6.3.0';
import { applyUiPreferences, initUiPreferences, setAccentFromHex, setAccentFromHsv, syncPickerToActiveTarget } from './theme.js?v=6.3.0';
import { closeDialog, copyText, formatLocationShort, indexProduct, openDialog, showToast } from './ui.js?v=6.3.0';

function bindEvents() {
  el.viewListBtn.addEventListener('click', () => setViewMode('list'));
  el.viewMapBtn.addEventListener('click', () => setViewMode('map'));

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
      clearFilters(); // altrimenti i filtri già attivi nascondevano parte dei prodotti variati
      setFilter('quick', 'changed');
      setViewMode('list');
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

  // Cambiando ricerca o filtri si riparte dall'inizio dei risultati, non da metà lista
  const refreshResults = () => {
    renderList();
    window.scrollTo({ top: 0 });
  };
  const resetFilters = () => { clearFilters(); refreshResults(); };

  el.searchInput.addEventListener('input', (ev) => { state.filters.search = ev.target.value; refreshResults(); });
  el.searchInput.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') el.searchInput.blur(); });
  document.getElementById('sortSelect').addEventListener('change', (ev) => { state.filters.sort = ev.target.value; refreshResults(); });
  for (const [domId, key] of FILTER_FIELDS) {
    const node = document.getElementById(domId);
    node.addEventListener(node.tagName === 'INPUT' ? 'input' : 'change', (ev) => { state.filters[key] = ev.target.value; refreshResults(); });
  }
  el.resetFiltersBtn.addEventListener('click', resetFilters);
  el.activeFilters.addEventListener('click', (ev) => {
    const chip = ev.target.closest('[data-clear-filter]');
    if (!chip) return;
    clearFilter(chip.dataset.clearFilter);
    refreshResults();
  });
  el.stats.addEventListener('click', (ev) => {
    if (!ev.target.closest('[data-show-unplaced]')) return;
    setFilter('table', 'unassigned');
    setViewMode('list'); // sulla mappa non comparirebbero: non hanno ancora una lucina
    window.scrollTo({ top: 0 });
  });

  const toggleDrawer = (open) => {
    el.filterDrawer.classList.toggle('hidden', !open);
    el.filterToggleBtn.setAttribute('aria-expanded', String(open));
  };
  el.filterToggleBtn.addEventListener('click', () => toggleDrawer(el.filterDrawer.classList.contains('hidden')));
  el.applyFiltersBtn.addEventListener('click', () => toggleDrawer(false));

  el.addProductFab.addEventListener('click', () => openNewProductDialog(getFilteredProducts().length ? '' : state.filters.search));
  el.list.addEventListener('click', (ev) => {
    const action = ev.target.closest('[data-empty-action]')?.dataset.emptyAction;
    if (action === 'reset') resetFilters();
    if (action === 'add') openNewProductDialog(state.filters.search);
  });
  bindNewProductForm();
  // In cima il bottone ha l'etichetta, scorrendo si riduce a un cerchio per coprire meno le card
  window.addEventListener('scroll', () => el.addProductFab.classList.toggle('fab--compact', window.scrollY > 80), { passive: true });

  const menuBtn = document.getElementById('menuToggleBtn');
  const toggleMenu = (open) => {
    el.menuDropdown.classList.toggle('hidden', !open);
    menuBtn.setAttribute('aria-expanded', String(open));
  };
  menuBtn.addEventListener('click', (ev) => { ev.stopPropagation(); toggleMenu(el.menuDropdown.classList.contains('hidden')); });
  document.addEventListener('click', (ev) => { if (!el.menuDropdown.contains(ev.target)) toggleMenu(false); });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') toggleMenu(false); });

  el.menuDropdown.addEventListener('click', async (ev) => {
    const item = ev.target.closest('[data-menu]');
    if (!item) return;
    toggleMenu(false);
    switch (item.dataset.menu) {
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
    await submitEan(el.eanManualInput.value.trim());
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


if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).then((reg) => reg.update()).catch(() => {});
}

initUiPreferences();
initMapZoom();
bindEvents();
loadProducts().catch(renderLoadError);
