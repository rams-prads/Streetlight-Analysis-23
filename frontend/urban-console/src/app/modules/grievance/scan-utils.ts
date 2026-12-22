/**
 * A scanned label opens /q/CODE. The code is kept on the device while the person signs in, then the report form picks it up once.
 * It is forgotten after half an hour, so a scan someone walked away from does not turn up in a later complaint.
 */
const KEY = 'urban_grv_scan';
const KEEP_MS = 30 * 60 * 1000;

/** What the QR code on a label says. */
export function labelUrl(code: string, origin = window.location.origin): string {
  return `${origin}/q/${encodeURIComponent(code)}`;
}

/** A code as printed: 2 to 4 letters, a dash and digits. Anything else in a link is not one of ours. */
export function cleanCode(v: string | null | undefined): string {
  const code = (v || '').trim().toUpperCase();
  return /^[A-Z]{2,4}-\d{1,12}$/.test(code) ? code : '';
}

export function rememberScan(code: string, now = Date.now()): void {
  try {
    if (cleanCode(code)) sessionStorage.setItem(KEY, JSON.stringify({ code: cleanCode(code), at: now }));
  } catch {
    /* storage blocked: the code can be typed on the form */
  }
}

/** The code waiting to be used; '' when there is none. */
export function waitingScan(now = Date.now()): string {
  try {
    const x = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    return x && now - x.at < KEEP_MS ? cleanCode(x.code) : '';
  } catch {
    return '';
  }
}

export function forgetScan(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* nothing was kept */
  }
}
