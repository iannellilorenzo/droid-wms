export async function apiRequest(url, options = {}) {
  const response = await fetch(url, {
    credentials: 'same-origin',
    ...options,
  });

  if (response.status === 401) {
    window.location.href = '/login';
    throw new Error('Sessione scaduta');
  }

  let data = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await response.json();
  }

  if (!response.ok) {
    const message = (data && data.error) || `Errore HTTP ${response.status}`;
    throw new Error(message);
  }

  return data;
}
