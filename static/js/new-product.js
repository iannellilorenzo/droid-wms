// Nuovo prodotto: apertura dal bottone in basso, precompilazione dalla ricerca, controllo doppioni.
import { apiRequest } from './api.js?v=6.3.0';
import { openEanForNewProduct } from './ean.js?v=6.3.0';
import { patchSingleProduct, showProductInList } from './list.js?v=6.3.0';
import { state } from './state.js?v=6.3.0';
import { closeDialog, escapeHtml, openDialog, showToast } from './ui.js?v=6.3.0';

const form = document.getElementById('addProductForm');
const errorBox = document.getElementById('addProductError');
const duplicateBox = document.getElementById('addProductDuplicate');
const submitBtn = document.getElementById('addProductSubmit');

// Chi cerca un prodotto e non lo trova ha già scritto qualcosa: lo riporto nel campo giusto.
function prefillFromQuery(query) {
  const text = query.trim();
  if (!text) return;
  const digits = text.replace(/ /g, '');
  const onlyDigits = /^[0-9]+$/.test(digits);
  if (onlyDigits && (digits.length === 12 || digits.length === 13)) form.elements.ean.value = digits;
  else if (onlyDigits && digits.length >= 5 && digits.length <= 8) form.elements.codice_mw.value = digits;
  else form.elements.titolo.value = text;
}

// 12 cifre (UPC) e 13 con lo zero davanti sono lo stesso codice
const sameEan = (a, b) => a.padStart(13, '0') === b.padStart(13, '0');

function findDuplicate() {
  const pim = form.elements.codice_mw.value.trim();
  const ean = form.elements.ean.value.trim();
  return state.products.find((p) => (pim && p.codice_mw === pim) || (ean && p.ean && sameEan(p.ean, ean))) || null;
}

function showError(message) {
  errorBox.textContent = message;
  errorBox.classList.toggle('hidden', !message);
}

function refreshDuplicate() {
  const dup = findDuplicate();
  duplicateBox.classList.toggle('hidden', !dup);
  submitBtn.disabled = Boolean(dup);
  duplicateBox.innerHTML = dup
    ? `<p class="text-sm mb-8">Esiste già: <strong>${escapeHtml(dup.titolo)}</strong> (${dup.giacenza} pz)</p>
       <button type="button" class="btn btn--secondary btn--full" data-goto-product="${dup.id}">Vai al prodotto</button>`
    : '';
}

export function openNewProductDialog(query = '') {
  // Un modulo già iniziato e chiuso per sbaglio non viene perso, tranne se si arriva da una nuova ricerca
  const started = ['titolo', 'codice_mw', 'ean', 'prezzo', 'note'].some((name) => form.elements[name].value.trim());
  if (query.trim() || !started) {
    form.reset();
    prefillFromQuery(query);
  }
  showError('');
  refreshDuplicate();
  openDialog('addProductModal');
  form.elements.titolo.focus();
}

export function bindNewProductForm() {
  form.addEventListener('input', () => { showError(''); refreshDuplicate(); });
  document.getElementById('addProductScanBtn').addEventListener('click', openEanForNewProduct);
  duplicateBox.addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-goto-product]');
    if (!btn) return;
    closeDialog('addProductModal');
    form.reset();
    showProductInList(Number(btn.dataset.gotoProduct));
  });
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (submitBtn.disabled) return;
    submitBtn.disabled = true; // un doppio tocco creava due prodotti uguali se mancava il PIM
    showError('');
    try {
      const created = await apiRequest('/api/products', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(new FormData(form).entries())) });
      patchSingleProduct(created);
      form.reset();
      closeDialog('addProductModal');
      showProductInList(created.id);
      showToast('Prodotto aggiunto');
    } catch (err) {
      showError(err.message);
    } finally {
      submitBtn.disabled = false;
    }
  });
}
