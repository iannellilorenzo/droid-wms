export async function apiRequest(url, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set('X-Requested-With', 'droid-wms');

  const response = await fetch(url, {
    credentials: 'same-origin',
    ...options,
    headers,
  });

  if (response.status === 401) {
    window.location.href = '/login';
    throw new Error('Sessione scaduta');
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    throw new Error((data && data.error) || `Errore HTTP ${response.status}`); } return data; } EOF  cat << 'EOF' > static/js/scanner.js const ZXING_CDN = 'https://cdn.jsdelivr.net/npm/@zxing/library@0.21.3/umd/index.min.js';  export class BarcodeScanner { constructor({ videoEl, onDetected, onStatus }) { this.videoEl = videoEl; this.onDetected = onDetected; this.onStatus = onStatus; this.stream = null; this.active = false; this.rafId = null; this.zxingReader = null; }  static isValidGtin(raw) { const digits = String(raw \vert{}\vert{} '').replace(/\D/g, ''); if (![8, 12, 13, 14].includes(digits.length)) return false; const body = digits.slice(0, -1); const check = Number(digits.slice(-1)); let sum = 0; for (let i = body.length - 1, pos = 0; i >= 0; i -= 1, pos += 1) { sum += Number(body[i]) * (pos \% 2 === 0 ? 3 : 1); } return ((10 - (sum \% 10)) \% 10) === check; }  static normalizeEan(raw) { const digits = String(raw \vert{}\vert{} '').replace(/\D/g, ''); if (!this.isValidGtin(digits)) return null; return digits.length === 12 ? `0${digits}` : digits;
  }

  async _ensureZxing() {
    if (window.ZXing) return window.ZXing;
    await new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = ZXING_CDN;
      script.async = true;
      script.onload = resolve;
      script.onerror = () => reject(new Error('Libreria scanner non raggiungibile'));
      document.head.appendChild(script);
    });
    return window.ZXing;
  }

  async startLive() {
    this.stop();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.onStatus('Fotocamera live non disponibile: usa Scatta foto o inserisci a mano.');
      return false;
    }

    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 } },
        audio: false,
      });
      this.videoEl.srcObject = this.stream;
      await this.videoEl.play();
      this.active = true;

      if ('BarcodeDetector' in window) {
        const detector = new window.BarcodeDetector({
          formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128'],
        });
        this._loopNativeDetector(detector);
      } else {
        this.onStatus('Avvio decoder universale...');
        const ZXing = await this._ensureZxing();
        this.zxingReader = new ZXing.BrowserMultiFormatReader();
        this.onStatus('');
        this.zxingReader.decodeFromVideoElement(this.videoEl, (result) => {
          if (!this.active || !result) return;
          const clean = BarcodeScanner.normalizeEan(result.getText());
          if (clean) {
            this.stop();
            this.onDetected(clean);
          }
        });
      }
      return true;
    } catch {
      this.stop();
      this.onStatus('Permesso fotocamera negato o non supportato: usa Scatta foto.');
      return false;
    }
  }

  _loopNativeDetector(detector) {
    const tick = async () => {
      if (!this.active) return;
      if (this.videoEl.readyState >= 2) {
        try {
          const codes = await detector.detect(this.videoEl);
          for (const item of codes) {
            const clean = BarcodeScanner.normalizeEan(item.rawValue);
            if (clean) {
              this.stop();
              this.onDetected(clean);
              return;
            }
          }
        } catch {
          // Ignora singolo frame non decodificabile
        }
      }
      this.rafId = requestAnimationFrame(tick);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  async decodeImageFile(file) {
    if (!file) return;
    this.onStatus('Analisi immagine in corso...');
    const objectUrl = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = objectUrl;
      await img.decode();

      if ('BarcodeDetector' in window) {
        const detector = new window.BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e'] });
        const codes = await detector.detect(img);
        for (const item of codes) {
          const clean = BarcodeScanner.normalizeEan(item.rawValue);
          if (clean) {
            this.onStatus('');
            this.onDetected(clean);
            return;
          }
        }
      }

      const ZXing = await this._ensureZxing();
      const reader = new ZXing.BrowserMultiFormatReader();
      const result = await reader.decodeFromImageElement(img);
      const clean = BarcodeScanner.normalizeEan(result && result.getText());
      if (clean) {
        this.onStatus('');
        this.onDetected(clean);
        return;
      }
      this.onStatus('Nessun EAN valido rilevato nella foto. Riprova o scrivilo sotto.');
    } catch {
      this.onStatus('Codice a barre non leggibile dalla foto. Inseriscilo manualmente.');
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }

  stop() {
    this.active = false;
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.zxingReader) {
      try {
        this.zxingReader.reset();
      } catch {
        // Ignore
      }
      this.zxingReader = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null;
    }
    if (this.videoEl) {
      this.videoEl.srcObject = null;
    }
  }
}
