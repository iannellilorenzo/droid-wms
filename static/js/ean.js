// Scanner EAN (fotocamera / foto) e salvataggio del codice.
import { apiRequest } from './api.js?v=6.2.0';
import { patchSingleProduct } from './list.js?v=6.2.0';
import { BarcodeScanner } from './scanner.js?v=6.2.0';
import { el, state } from './state.js?v=6.2.0';
import { closeDialog, openDialog, showToast } from './ui.js?v=6.2.0';

export const scanner = new BarcodeScanner({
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

export async function saveProductEan(id, ean) {
  try {
    const updated = await apiRequest(`/api/ean/${id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ean }) });
    patchSingleProduct(updated);
    closeDialog('eanScanModal');
    showToast(`EAN ${updated.ean} salvato!`);
  } catch (err) { showToast(err.message); }
}

export async function openEanModal(id) {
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
