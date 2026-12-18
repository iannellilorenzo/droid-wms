const SUPPORTED_FORMATS = ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128'];
const ZXING_CDN = 'https://cdn.jsdelivr.net/npm/@zxing/library@0.21.3/umd/index.min.js';

export function isValidGtinChecksum(digits) {
  if (!/^\d+$/.test(digits) || ![8, 12, 13, 14].includes(digits.length)) {
    return false;
  }
  const body = digits.slice(0, -1);
  const check = Number(digits.slice(-1));
  let total = 0;
  for (let i = body.length - 1, pos = 0; i >= 0; i--, pos++) {
    const weight = pos % 2 === 0 ? 3 : 1;
    total += Number(body[i]) * weight;
  }
  const expected = (10 - (total % 10)) % 10;
  return check === expected;
}

export class BarcodeScanner {
  constructor({ videoEl, onDetected, onStatus }) {
    this.videoEl = videoEl;
    this.onDetected = onDetected;
    this.onStatus = onStatus;
    this.stream = null;
    this.active = false;
    this._zxingPromise = null;
    // Ogni stop() apre una nuova "sessione": le operazioni async partite prima (permesso
    // fotocamera, caricamento ZXing, decodifica foto) capiscono di essere state annullate.
    this._session = 0;
  }

  _isCurrent(session) {
    return session === this._session;
  }

  static extractValidEan(rawValue) {
    const digits = String(rawValue || '').replace(/\D/g, '');
    if (digits.length === 12 && isValidGtinChecksum(digits)) {
      return `0${digits}`;
    }
    if (digits.length === 13 && isValidGtinChecksum(digits)) {
      return digits;
    }
    return null;
  }

  async ensureZxing() {
    if (window.ZXing) return window.ZXing;
    if (this._zxingPromise) return this._zxingPromise;

    this._zxingPromise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = ZXING_CDN;
      script.async = true;
      script.onload = () => (window.ZXing ? resolve(window.ZXing) : reject(new Error('ZXing non disponibile')));
      script.onerror = () => {
        this._zxingPromise = null;
        reject(new Error('Impossibile caricare decoder ZXing'));
      };
      document.head.appendChild(script);
    });
    return this._zxingPromise;
  }

  decodeCanvasWithZxing(ZXing, canvas) {
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    const { data, width, height } = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const luminances = new Uint8ClampedArray(width * height);
    for (let i = 0, j = 0; i < data.length; i += 4, j++) {
      luminances[j] = (data[i] * 77 + data[i + 1] * 150 + data[i + 2] * 29) >> 8;
    }

    const source = new ZXing.PlanarYUVLuminanceSource(luminances, width, height, 0, 0, width, height, false);
    const bitmap = new ZXing.BinaryBitmap(new ZXing.HybridBinarizer(source));
    const hints = new Map([
      [ZXing.DecodeHintType.POSSIBLE_FORMATS, [
        ZXing.BarcodeFormat.EAN_13,
        ZXing.BarcodeFormat.EAN_8,
        ZXing.BarcodeFormat.UPC_A,
        ZXing.BarcodeFormat.UPC_E,
        ZXing.BarcodeFormat.CODE_128,
      ]],
      [ZXing.DecodeHintType.TRY_HARDER, true],
    ]);

    const reader = new ZXing.MultiFormatReader();
    reader.setHints(hints);
    const result = reader.decode(bitmap);
    return result ? result.getText() : null;
  }

  async startLive() {
    this.stop();
    const session = this._session;

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.onStatus('Fotocamera live non disponibile: usa "Scatta foto" oppure inserisci l’EAN a mano.');
      return false;
    }

    const hasNative = 'BarcodeDetector' in window;
    let ZXing = null;

    if (!hasNative) {
      this.onStatus('Caricamento scanner Firefox/Safari...');
      try {
        ZXing = await this.ensureZxing();
        if (!this._isCurrent(session)) return false;
        this.onStatus('');
      } catch {
        if (!this._isCurrent(session)) return false;
        this.onStatus('Scanner live offline non disponibile su questo browser: usa "Scatta foto" o digita l’EAN.');
        return false;
      }
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      if (!this._isCurrent(session)) {
        // il modal è stato chiuso mentre il browser chiedeva il permesso: spegni subito
        stream.getTracks().forEach((track) => track.stop());
        return false;
      }
      this.stream = stream;
      this.videoEl.srcObject = stream;
      await this.videoEl.play();
      if (!this._isCurrent(session)) return false;
      this.active = true;

      if (hasNative) {
        this._runNativeLoop();
      } else {
        this._runZxingLoop(ZXing);
      }
      return true;
    } catch {
      if (!this._isCurrent(session)) return false;
      this.stop();
      this.onStatus('Permesso fotocamera negato: usa "Scatta foto" oppure inserisci l’EAN manualmente.');
      return false;
    }
  }

  _runNativeLoop() {
    const detector = new BarcodeDetector({ formats: SUPPORTED_FORMATS });
    const step = async () => {
      if (!this.active) return;
      try {
        if (this.videoEl.readyState >= 2) {
          const codes = await detector.detect(this.videoEl);
          for (const item of codes) {
            const ean = BarcodeScanner.extractValidEan(item.rawValue);
            if (ean) {
              this.stop();
              if (navigator.vibrate) navigator.vibrate(75);
              await this.onDetected(ean);
              return;
            }
          }
        }
      } catch {}
      if (this.active) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  _runZxingLoop(ZXing) {
    const canvas = document.createElement('canvas');
    const step = async () => {
      if (!this.active) return;
      try {
        if (this.videoEl.readyState >= 2 && this.videoEl.videoWidth > 0) {
          const targetW = Math.min(800, this.videoEl.videoWidth);
          const scale = targetW / this.videoEl.videoWidth;
          canvas.width = targetW;
          canvas.height = Math.round(this.videoEl.videoHeight * scale);
          canvas.getContext('2d').drawImage(this.videoEl, 0, 0, canvas.width, canvas.height);

          const raw = this.decodeCanvasWithZxing(ZXing, canvas);
          const ean = BarcodeScanner.extractValidEan(raw);
          if (ean) {
            this.stop();
            if (navigator.vibrate) navigator.vibrate(75);
            await this.onDetected(ean);
            return;
          }
        }
      } catch {}
      if (this.active) setTimeout(step, 220);
    };
    setTimeout(step, 240);
  }

  async decodeImageFile(file) {
    const session = this._session;
    this.onStatus('Analisi immagine in corso...');
    const objectUrl = URL.createObjectURL(file);
    try {
      const img = await new Promise((resolve, reject) => {
        const el = new Image();
        el.onload = () => resolve(el);
        el.onerror = reject;
        el.src = objectUrl;
      });

      const maxW = 1280;
      const scale = img.width > maxW ? maxW / img.width : 1;
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);

      let raw = null;
      if ('BarcodeDetector' in window) {
        const detector = new BarcodeDetector({ formats: SUPPORTED_FORMATS });
        const codes = await detector.detect(canvas);
        if (codes.length) raw = codes[0].rawValue;
      } else {
        const ZXing = await this.ensureZxing();
        raw = this.decodeCanvasWithZxing(ZXing, canvas);
      }

      if (!this._isCurrent(session)) return;
      const ean = BarcodeScanner.extractValidEan(raw);
      if (!ean) {
        this.onStatus('Nessun codice EAN valido rilevato nella foto: avvicinati al cartellino o digita il codice.');
        return;
      }
      this.onStatus('');
      await this.onDetected(ean);
    } catch {
      if (!this._isCurrent(session)) return;
      this.onStatus('Codice non leggibile dalla foto: riprova con più luce o digita l’EAN.');
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }

  stop() {
    this._session += 1;
    this.active = false;
    if (this.stream) {
      this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null;
    }
    if (this.videoEl) {
      this.videoEl.srcObject = null;
    }
  }
}
