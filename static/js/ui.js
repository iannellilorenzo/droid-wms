// Utility di interfaccia: toast, dialog, formattazione, appunti.
import { scanner } from './ean.js?v=6.3.0';
import { el, state } from './state.js?v=6.3.0';
import { syncPickerToActiveTarget } from './theme.js?v=6.3.0';

export let toastTimer = null;
// Popover = livello superiore del browser: prima, con un dialog aperto, il messaggio (anche
// d'errore) restava nascosto dietro. Chiudo e riapro per stare sopra all'ultimo dialog aperto.
function raiseToast() {
  if (typeof el.toast.showPopover !== 'function') return;
  if (el.toast.matches(':popover-open')) el.toast.hidePopover();
  el.toast.showPopover();
}

export function showToast(message, { undoMovementId = null } = {}) {
  el.toastText.textContent = message;
  state.lastMovementId = undoMovementId;
  el.toastUndoBtn.classList.toggle('hidden', !undoMovementId);
  raiseToast();
  el.toast.classList.add('toast--visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.toast.classList.remove('toast--visible');
    state.lastMovementId = null;
  }, undoMovementId ? 4200 : 2500);
}

export function escapeHtml(value) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

export function formatPrice(price) {
  if (price === null || price === undefined || Number.isNaN(Number(price))) return 'N/A';
  return `€ ${Number(price).toFixed(2).replace('.', ',')}`;
}

export function getTableName(id) {
  const t = state.tavoli.find((x) => x.id === Number(id));
  return t ? t.nome : `Tavolo ${id}`;
}

export function formatLocationShort(p) {
  if (!p.tavolo || !p.lato || !p.posizione) return "Dov'è";
  const side = p.lato === 'interna' ? 'Int' : 'Est';
  return `${getTableName(p.tavolo)} • ${side} ${p.posizione}`;
}

export function indexProduct(p) {
  const specText = Object.values(p.specs || {}).join(' ');
  const locText = p.tavolo ? `${getTableName(p.tavolo)} ${p.lato || ''} ${p.posizione || ''}` : '';
  p._search = `${p.titolo} ${p.codice_mw || ''} ${p.ean || ''} ${p.note || ''} ${specText} ${locText}`.toLowerCase();
  p._searchWords = p._search.split(/[^a-z0-9àèéìòù]+/).filter(Boolean);
  p._searchCompact = p._search.replace(/[^a-z0-9]/g, '');
  return p;
}

export function openDialog(id) {
  const dlg = document.getElementById(id);
  if (dlg && !dlg.open) dlg.showModal();
  if (id === 'customizeModal') syncPickerToActiveTarget();
}

export function closeDialog(id) {
  if (id === 'eanScanModal') scanner.stop();
  const dlg = document.getElementById(id);
  if (dlg && dlg.open) dlg.close();
}

export async function copyText(text) {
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
