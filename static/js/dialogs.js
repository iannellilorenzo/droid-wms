// Dialog secondari: movimenti, prezzo, report, backup, tavoli.
import { apiRequest } from './api.js?v=6.1.4';
import { el, state } from './state.js?v=6.1.4';
import { escapeHtml, openDialog } from './ui.js?v=6.1.4';

export const MOTIVO_LABELS = { manuale: '', creazione: 'nuovo prodotto' };

export async function openMovementsDialog() {
  const box = document.getElementById('movementsList');
  box.innerHTML = '<div class="text-muted text-sm">Caricamento…</div>';
  openDialog('movementsModal');
  try {
    const { movements } = await apiRequest('/api/movements');
    const filterBtn = '<button type="button" class="btn btn--secondary btn--full mb-12" data-movements-filter>Mostra nella lista i prodotti variati oggi</button>';
    if (!movements.length) {
      box.innerHTML = `${filterBtn}<div class="text-muted text-sm">Nessun movimento registrato oggi.</div>`;
      return;
    }
    box.innerHTML = filterBtn + movements.map((m) => {
      const sign = m.delta > 0 ? `+${m.delta}` : String(m.delta);
      const motivo = MOTIVO_LABELS[m.motivo] ?? m.motivo;
      const undo = m.annullabile
        ? `<button type="button" class="btn btn--secondary btn--sm" data-undo-movement="${m.id}">Annulla</button>`
        : '';
      return `<div class="report-row">
        <div><strong>${escapeHtml(m.titolo_snapshot)}</strong><br>
          <span class="text-muted text-sm">${escapeHtml(m.ora)} • ${m.giacenza_prima} → ${m.giacenza_dopo} pz${motivo ? ` • ${escapeHtml(motivo)}` : ''}</span></div>
        <div class="row"><strong>${sign}</strong>${undo}</div>
      </div>`;
    }).join('');
  } catch (err) {
    box.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`;
  }
}

export function openPriceDialog(product) {
  state.activeProductId = product.id;
  el.priceProductLabel.textContent = product.titolo;
  el.priceInput.value = product.prezzo !== null ? String(product.prezzo).replace('.', ',') : '';
  openDialog('editPriceModal');
  el.priceInput.focus();
  el.priceInput.select();
}

export function renderActiveReportTab() {
  const data = state.reportData;
  if (!data) return;
  document.querySelectorAll('[data-report-tab]').forEach((btn) => btn.classList.toggle('tab-btn--active', btn.dataset.reportTab === state.activeReportTab));
  const stale = Number(data.meta.movimenti_giorni_precedenti || 0);
  const staleHtml = stale > 0
    ? `<div class="conflict-box text-sm mb-12">⚠️ Ci sono ${stale} movimenti di giorni precedenti non chiusi: non sono conteggiati qui. Usa "Chiudi giornata" per azzerarli.</div>`
    : '';
  const who = [data.meta.promoter ? `<strong>${escapeHtml(data.meta.promoter)}</strong>` : '', escapeHtml(data.meta.store || '')].filter(Boolean).join(' • ');
  const when = `Data: ${escapeHtml(data.meta.date)}${data.meta.hours ? ` • Orario: ${escapeHtml(data.meta.hours)}` : ''}`;
  const metaHtml = `${staleHtml}<div class="report-meta">${who ? `${who}<br>` : ''}<span class="text-muted">${when}</span></div>`;
  if (state.activeReportTab === 'lenovo' || state.activeReportTab === 'intel') {
    const block = data[state.activeReportTab];
    const itemsHtml = block.items.length
      ? block.items.map((it) => `<div class="report-row"><div><strong>${escapeHtml(it.modello)}</strong><br><span class="text-muted">PIM: ${escapeHtml(it.pim)} • Prezzo: ${escapeHtml(it.prezzo_fmt)}</span></div><strong>Q.tà: ${it.quantita}</strong></div>`).join('')
      : '<div class="text-muted text-sm">Nessuna vendita registrata oggi.</div>';
    el.reportContent.innerHTML = `${metaHtml}<div class="report-group mb-12">${itemsHtml}</div><button type="button" id="copyReportTextBtn" class="btn btn--full">📋 Copia report testo</button>`;
    return;
  }
  const sectionsHtml = data.hp.sections.map((sec) => {
    const rows = sec.items.length
      ? sec.items.map((it) => `<div class="report-row"><div><strong>${escapeHtml(it.modello)}</strong></div><div class="text-sm">${escapeHtml(it.prezzo_fmt)} • <strong>x${it.quantita}</strong></div></div>`).join('')
      : '<div class="text-muted text-sm">Nessun modello venduto</div>';
    const weighted = sec.media_ponderata !== null && sec.media_ponderata !== sec.media_prezzo
      ? `<div class="report-avg"><span>Per pezzo venduto (ponderata)</span><span>${escapeHtml(sec.media_ponderata_fmt)}</span></div>`
      : '';
    const missing = sec.prezzi_mancanti
      ? `<div class="text-muted text-sm">${sec.prezzi_mancanti} modelli senza prezzo esclusi dalla media</div>`
      : '';
    return `<div class="report-group"><div class="report-group__head"><span>${escapeHtml(sec.categoria)}</span><span>${sec.items.length} modelli</span></div>${rows}<div class="report-avg"><span>Media prezzo ${escapeHtml(sec.categoria)}</span><span>${escapeHtml(sec.media_prezzo_fmt)}</span></div>${weighted}${missing}</div>`;
  }).join('');
  el.reportContent.innerHTML = `${metaHtml}${sectionsHtml}<button type="button" id="copyReportTextBtn" class="btn btn--full">📋 Copia report HP</button>`;
}

export async function openReportsDialog() {
  openDialog('reportsModal');
  el.reportContent.innerHTML = '<div class="text-muted text-sm">Generazione report in corso...</div>';
  try { state.reportData = await apiRequest('/api/reports'); renderActiveReportTab(); }
  catch (err) { el.reportContent.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`; }
}

export async function openBackupDialog() {
  openDialog('backupModal');
  el.backupList.innerHTML = '<div class="text-muted text-sm">Caricamento backup...</div>';
  try {
    const data = await apiRequest('/api/backups');
    const files = data.backups || [];
    el.backupList.innerHTML = files.length
      ? files.map((b) => `<div class="row row--between mb-8"><div class="text-sm"><strong>${escapeHtml(b.name)}</strong><br><span class="text-muted">${escapeHtml(b.size_kb)} KB • ${escapeHtml(b.mtime)}</span></div><a class="btn btn--secondary" href="/api/backups/${encodeURIComponent(b.name)}">Scarica</a></div>`).join('')
      : '<div class="text-muted text-sm">Nessun backup disponibile.</div>';
  } catch (err) { el.backupList.innerHTML = `<div class="text-amber text-sm">${escapeHtml(err.message)}</div>`; }
}

export function openTablesDialog() {
  document.getElementById('tablesInputsList').innerHTML = state.tavoli.map((t) => `
    <div class="mb-8">
      <label class="field-label">Tavolo ${t.id}</label>
      <input type="text" class="input" data-table-id="${t.id}" value="${escapeHtml(t.nome)}" maxlength="40" required>
    </div>`).join('');
  openDialog('tablesModal');
}
