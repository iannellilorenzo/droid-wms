// Tema chiaro/scuro, colori personalizzati, contrasto e selettore colore tipo Paint.
import { THEME_STORAGE_KEY, el, state } from './state.js?v=6.1.4';

export function hexToRgb(hex) {
  const clean = hex.replace('#', '');
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return null;
  const num = parseInt(clean, 16);
  return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
}

export function rgbToHex(r, g, b) {
  return '#' + [r, g, b].map((x) => Math.max(0, Math.min(255, Math.round(x))).toString(16).padStart(2, '0')).join('');
}

export function hsvToRgb(h, s, v) {
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  let r1 = 0, g1 = 0, b1 = 0;
  if (h < 60) [r1, g1, b1] = [c, x, 0];
  else if (h < 120) [r1, g1, b1] = [x, c, 0];
  else if (h < 180) [r1, g1, b1] = [0, c, x];
  else if (h < 240) [r1, g1, b1] = [0, x, c];
  else if (h < 300) [r1, g1, b1] = [x, 0, c];
  else [r1, g1, b1] = [c, 0, x];
  return { r: (r1 + m) * 255, g: (g1 + m) * 255, b: (b1 + m) * 255 };
}

export function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  const s = max === 0 ? 0 : d / max;
  if (d !== 0) {
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) * 60;
    else if (max === g) h = ((b - r) / d + 2) * 60;
    else h = ((r - g) / d + 4) * 60;
  }
  return { h, s, v: max };
}

export function getTargetColor(target = state.ui.activeTarget) {
  return state.ui[target] || state.ui.accent;
}

export function syncPickerToActiveTarget() {
  const hex = getTargetColor();
  const rgb = hexToRgb(hex);
  if (rgb) state.ui.hsv = rgbToHsv(rgb.r, rgb.g, rgb.b);
  if (el.paintHexInput) el.paintHexInput.value = hex.toUpperCase();
  if (el.paintSwatch) el.paintSwatch.style.background = hex;
  if (el.paintHue) el.paintHue.value = String(Math.round(state.ui.hsv.h));
  document.querySelectorAll('[data-color-target]').forEach((btn) => {
    btn.classList.toggle('tab-btn--active', btn.dataset.colorTarget === state.ui.activeTarget);
  });
  renderPaintCanvas();
}

export function relativeLuminance({ r, g, b }) {
  const lin = (c) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

export function contrastRatio(a, b) {
  const [hi, lo] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// Colore scelto dall'utente usato come TESTO: se su questo tema non si legge (es. giallo
// su bianco, blu scuro su nero), lo scurisce/schiarisce quanto basta per contrasto >= 4.5:1.
export function readableTextColor(hex, theme) {
  const rgb = hexToRgb(hex);
  if (!rgb) return hex;
  const bg = theme === 'light' ? { r: 238, g: 240, b: 244 } : { r: 24, g: 24, b: 31 };
  const toward = theme === 'light' ? 0 : 255;
  for (let t = 0; t <= 1.0001; t += 0.05) {
    const mixed = {
      r: Math.round(rgb.r + (toward - rgb.r) * t),
      g: Math.round(rgb.g + (toward - rgb.g) * t),
      b: Math.round(rgb.b + (toward - rgb.b) * t),
    };
    if (contrastRatio(mixed, bg) >= 4.5) return rgbToHex(mixed.r, mixed.g, mixed.b);
  }
  return theme === 'light' ? '#000000' : '#ffffff';
}

export function applyUiPreferences({ persist = true } = {}) {
  const root = document.documentElement;
  if (state.ui.theme === 'light') root.setAttribute('data-theme', 'light');
  else root.removeAttribute('data-theme');
  const rgb = hexToRgb(state.ui.accent);
  // testo sopra il colore pieno: nero o bianco, quello con più contrasto
  const fg = rgb && contrastRatio(rgb, { r: 9, g: 9, b: 11 }) >= contrastRatio(rgb, { r: 255, g: 255, b: 255 }) ? '#09090b' : '#ffffff';
  root.style.setProperty('--accent', state.ui.accent);
  root.style.setProperty('--accent-fg', fg);
  root.style.setProperty('--accent-text', readableTextColor(state.ui.accent, state.ui.theme));
  root.style.setProperty('--esposto-color', state.ui.esposto);
  root.style.setProperty('--esposto-fg', readableTextColor(state.ui.esposto, state.ui.theme));
  root.style.setProperty('--delta-neg-color', state.ui.neg);
  root.style.setProperty('--delta-neg-fg', readableTextColor(state.ui.neg, state.ui.theme));
  root.style.setProperty('--delta-pos-color', state.ui.pos);
  root.style.setProperty('--delta-pos-fg', readableTextColor(state.ui.pos, state.ui.theme));

  if (el.themeToggleBtn) el.themeToggleBtn.textContent = state.ui.theme === 'dark' ? '🌙 Tema Scuro (attivo)' : '☀️ Tema Chiaro (attivo)';
  const activeHex = getTargetColor();
  if (el.paintHexInput) el.paintHexInput.value = activeHex.toUpperCase();
  if (el.paintSwatch) el.paintSwatch.style.background = activeHex;
  if (el.paintHue) el.paintHue.value = String(Math.round(state.ui.hsv.h));

  if (persist) {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({
        theme: state.ui.theme,
        accent: state.ui.accent,
        esposto: state.ui.esposto,
        neg: state.ui.neg,
        pos: state.ui.pos,
      }));
    } catch {}
  }
}

export function renderPaintCanvas() {
  if (!el.paintCanvas) return;
  const ctx = el.paintCanvas.getContext('2d');
  const w = el.paintCanvas.width, h = el.paintCanvas.height;
  ctx.fillStyle = `hsl(${state.ui.hsv.h}, 100%, 50%)`;
  ctx.fillRect(0, 0, w, h);
  const wg = ctx.createLinearGradient(0, 0, w, 0);
  wg.addColorStop(0, 'rgba(255,255,255,1)');
  wg.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = wg;
  ctx.fillRect(0, 0, w, h);
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  bg.addColorStop(0, 'rgba(0,0,0,0)');
  bg.addColorStop(1, 'rgba(0,0,0,1)');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);
  el.paintCursor.style.left = `${state.ui.hsv.s * 100}%`;
  el.paintCursor.style.top = `${(1 - state.ui.hsv.v) * 100}%`;
}

export function setAccentFromHsv(h, s, v) {
  state.ui.hsv = { h, s, v };
  const { r, g, b } = hsvToRgb(h, s, v);
  state.ui[state.ui.activeTarget] = rgbToHex(r, g, b);
  applyUiPreferences();
  renderPaintCanvas();
}

export function setAccentFromHex(hex) {
  const norm = hex.startsWith('#') ? hex : `#${hex}`;
  const rgb = hexToRgb(norm);
  if (!rgb) return false;
  state.ui[state.ui.activeTarget] = norm.toLowerCase();
  state.ui.hsv = rgbToHsv(rgb.r, rgb.g, rgb.b);
  applyUiPreferences();
  renderPaintCanvas();
  return true;
}

export function initUiPreferences() {
  try {
    const raw = localStorage.getItem(THEME_STORAGE_KEY);
    if (raw) {
      const saved = JSON.parse(raw);
      if (saved.theme === 'light' || saved.theme === 'dark') state.ui.theme = saved.theme;
      if (saved.accent && hexToRgb(saved.accent)) state.ui.accent = saved.accent;
      if (saved.esposto && hexToRgb(saved.esposto)) state.ui.esposto = saved.esposto;
      if (saved.neg && hexToRgb(saved.neg)) state.ui.neg = saved.neg;
      if (saved.pos && hexToRgb(saved.pos)) state.ui.pos = saved.pos;
    }
  } catch {}
  syncPickerToActiveTarget();
  applyUiPreferences({ persist: false });
}
