export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

const GATEWAY_STATUSES = new Set([502, 503, 504]);

export async function apiRequest(url, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set('X-Requested-With', 'droid-wms');
  // ngrok free: senza questo header le richieste del browser possono ricevere
  // la pagina HTML intermedia "You are about to visit..." al posto del JSON.
  headers.set('ngrok-skip-browser-warning', '1');

  let response;
  try {
    response = await fetch(url, {
      credentials: 'same-origin',
      cache: 'no-store',
      ...options,
      headers,
    });
  } catch {
    const offline = typeof navigator !== 'undefined' && navigator.onLine === false;
    throw new ApiError(
      offline
        ? 'Sei offline: controlla la connessione e riprova.'
        : 'Server non raggiungibile: il tunnel o il telefono potrebbero essere in riavvio, riprova tra poco.',
      0,
    );
  }

  if (response.status === 401) {
    window.location.href = '/login';
    throw new ApiError('Sessione scaduta', 401);
  }

  const contentType = (response.headers.get('content-type') || '').toLowerCase();
  const isJson = contentType.includes('application/json');
  let data = null;
  if (isJson) {
    try {
      data = await response.json();
    } catch {
      throw new ApiError('Risposta del server non leggibile: riprova.', response.status);
    }
  }

  if (!response.ok) {
    if (data && data.error) throw new ApiError(data.error, response.status);
    if (GATEWAY_STATUSES.has(response.status)) {
      throw new ApiError(`Server in avvio o tunnel non disponibile (HTTP ${response.status}): riprova tra qualche secondo.`, response.status);
    }
    throw new ApiError(`Errore HTTP ${response.status}`, response.status);
  }

  if (!isJson) {
    // Tipicamente la pagina intermedia di ngrok o un proxy: ricaricando la pagina
    // l'utente vede quella pagina e può proseguire.
    throw new ApiError('Risposta inattesa dal server (pagina intermedia del tunnel?): ricarica la pagina.', response.status);
  }

  return data;
}
