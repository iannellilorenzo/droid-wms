// Scanner EAN (fotocamera / foto) e salvataggio del codice.
import { apiRequest } from './api.js?v=6.3.0';
import { patchSingleProduct } from './list.js?v=6.3.0';
import { BarcodeScanner } from './scanner.js?v=6.3.0';
import { el, state } from './state.js?v=6.3.0';
import { closeDialog, openDialog, showToast } from './ui.js?v=6.3.0';

export const scanner = new BarcodeScanner({
  videoEl: document.getElementById('eanVideo'),
  onStatus: (msg) => {
    el.eanScanStatus.textContent = msg;
    el.eanScanStatus.classList.toggle('hidden', !msg);
  },
  onDetected: async (ean) => {
    el.eanManualInput.value = ean;
    await submitEan(ean);
  },
});

// Lo stesso dialog serve a due cose: salvare l'EAN di un prodotto o compilare il modulo "Nuovo prodotto"
export async function submitEan(ean) {
  if (state.eanForNewProduct) {
    const input = document.getElementById('addEan');
    input.value = ean;
    closeDialog('eanScanModal');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return;
  }
  if (state.activeProductId) await saveProductEan(state.activeProductId, ean);
}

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
  state.eanForNewProduct = false;
  await startEanDialog(product.titolo, product.ean || '');
}

export async function openEanForNewProduct() {
  state.activeProductId = null;
  state.eanForNewProduct = true;
  await startEanDialog('Nuovo prodotto', document.getElementById('addEan').value.trim());
}

async function startEanDialog(label, currentEan) {
  el.eanProductLabel.textContent = label;
  el.eanManualInput.value = currentEan;
  el.eanCameraBox.classList.add('hidden');
  el.eanScanStatus.classList.add('hidden');
  openDialog('eanScanModal');
  const started = await scanner.startLive();
  el.eanCameraBox.classList.toggle('hidden', !started);
}
