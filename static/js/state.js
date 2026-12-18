// Costanti, stato condiviso dell'app e riferimenti agli elementi del DOM.

export const TARGET_LABELS = { lenovo: 'TARGET LENOVO', hp: 'TARGET HP', intel: 'TARGET INTEL 3ª' };
export const THEME_STORAGE_KEY = 'droid_wms_ui_prefs_v1';
export const MAP_ZOOM_STORAGE_KEY = 'droid_wms_map_zoom_v1';
export const ASSIGN_MAX_RESULTS = 30;
export const MAX_CSV_BYTES = 5 * 1024 * 1024; // allineato a services/csv_importer.py
export const DEFAULT_TAVOLI = [
  { id: 1, nome: 'Bancali' },
  { id: 2, nome: 'Professionali' },
  { id: 3, nome: 'Ultraportabilità' },
  { id: 4, nome: 'Gaming' },
  { id: 5, nome: 'Scuola e Tempo Libero 1' },
  { id: 6, nome: 'Scuola e Tempo Libero 2' },
];

export const state = {
  products: [],
  tavoli: [...DEFAULT_TAVOLI],
  viewMode: 'list',
  expandedIds: new Set(),
  activeProductId: null,
  eanForNewProduct: false,
  lastMovementId: null,
  reportData: null,
  activeReportTab: 'lenovo',
  locDraft: { tavolo: 2, lato: 'interna', posizione: 1 },
  selectedMapSlot: null,
  assignTargetSlot: null,
  ui: { theme: 'dark', activeTarget: 'accent', accent: '#38bdf8', esposto: '#34d399', neg: '#f472b6', pos: '#c084fc', hsv: { h: 199, s: 0.77, v: 0.97 } },
  filters: { search: '', sort: 'esposto', quick: 'all', target: '', brand: '', ram: '', ssd: '', gpuOnly: '', table: '', maxPrice: '' },
};

export const el = {
  list: document.getElementById('productList'),
  mapView: document.getElementById('storeMapView'),
  mapRowTop: document.getElementById('mapRowTop'),
  mapRowBottom: document.getElementById('mapRowBottom'),
  mapInspector: document.getElementById('mapInspector'),
  mapFrame: document.getElementById('mapFrame'),
  mapScroll: document.getElementById('mapScroll'),
  storeMap: document.getElementById('storeMap'),
  mapZoomBtn: document.getElementById('mapZoomBtn'),
  mapScrollHint: document.getElementById('mapScrollHint'),
  viewListBtn: document.getElementById('viewListBtn'),
  viewMapBtn: document.getElementById('viewMapBtn'),
  stats: document.getElementById('statsText'),
  searchInput: document.getElementById('searchInput'),
  filterDrawer: document.getElementById('filterDrawer'),
  filterToggleBtn: document.getElementById('filterToggleBtn'),
  resetFiltersBtn: document.getElementById('resetFiltersBtn'),
  applyFiltersBtn: document.getElementById('applyFiltersBtn'),
  activeFilters: document.getElementById('activeFilters'),
  addProductFab: document.getElementById('addProductFab'),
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
  noteProductLabel: document.getElementById('noteProductLabel'),
  noteTextarea: document.getElementById('noteTextarea'),
  deleteProductLabel: document.getElementById('deleteProductLabel'),
  backupList: document.getElementById('backupList'),
  reportContent: document.getElementById('reportContent'),
  themeToggleBtn: document.getElementById('themeToggleBtn'),
  paintBox: document.getElementById('paintBox'),
  paintCanvas: document.getElementById('paintCanvas'),
  paintCursor: document.getElementById('paintCursor'),
  paintHue: document.getElementById('paintHue'),
  paintHexInput: document.getElementById('paintHexInput'),
  paintSwatch: document.getElementById('paintSwatch'),
};
