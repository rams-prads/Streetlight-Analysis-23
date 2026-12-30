import { Component, OnInit, inject } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { KeycloakAuthService } from '../../core/services/keycloak.service';

/**
 * The QR code on a shelf, an item or a tool opens /s/<kind>/<code>. Where it leads is kept on the device while the person signs in, then the
 * stores open there. It is forgotten after half an hour, or once it has been used.
 */
const KEY = 'urban_inv_label';
const KEEP_MS = 30 * 60 * 1000;
const CODE = /^[A-Z0-9][A-Z0-9._-]{0,29}$/;

/** The page a label's address stands for; '' when it is not one of ours. */
export function labelPage(parts: string[]): string {
  const [kind, ...rest] = parts, codes = rest.map((c) => c.trim().toUpperCase());
  if (!codes.length || codes.some((c) => !CODE.test(c))) return '';
  if (kind === 'i' && codes.length === 1) return `items/${codes[0]}`;
  if (kind === 'b' && codes.length === 2) return `stock?store=${codes[0]}&bin=${codes[1]}`;
  if (kind === 't' && codes.length === 1) return `tools?search=${codes[0]}`;
  return '';
}

export function rememberLabel(page: string, now = Date.now()): void {
  try {
    if (page) sessionStorage.setItem(KEY, JSON.stringify({ page, at: now }));
  } catch {
    /* storage blocked: the code can be typed */
  }
}

/** The page waiting to be opened, once; '' when there is none. */
export function takeLabel(now = Date.now()): string {
  try {
    const x = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    sessionStorage.removeItem(KEY);
    return x && now - x.at < KEEP_MS ? String(x.page) : '';
  } catch {
    return '';
  }
}

/** Where a scanned label lands: someone signed in goes on at once, anyone else signs in first. */
@Component({ selector: 'app-inv-link', standalone: true, template: `<p class="pj-sr-only" role="status">Opening the stores…</p>` })
export class InvLinkComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);

  ngOnInit(): void {
    rememberLabel(labelPage(this.route.snapshot.url.slice(1).map((s) => s.path)));
    this.auth.rememberModule('INV');
    this.router.navigate(['/modules/inv'], { replaceUrl: true });
  }
}
