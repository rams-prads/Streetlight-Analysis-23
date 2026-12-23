import { Component, OnInit, inject } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { KeycloakAuthService } from '../../core/services/keycloak.service';

/**
 * The QR code at a parking place opens /park/CODE. The code is kept on the device while the person signs in, then the Parking page opens at that place.
 * It is forgotten after half an hour, or once it has been used.
 */
const KEY = 'urban_uch_bay';
const KEEP_MS = 30 * 60 * 1000;

export function bayUrl(code: string, origin = window.location.origin): string {
  return `${origin}/park/${encodeURIComponent(code)}`;
}

/** A place's short code: capital letters, numbers and dashes. Anything else in a link is not one of ours. */
export function cleanBay(v: string | null | undefined): string {
  const code = (v || '').trim().toUpperCase();
  return /^[A-Z0-9][A-Z0-9-]{1,29}$/.test(code) ? code : '';
}

export function rememberBay(code: string, now = Date.now()): void {
  try {
    if (cleanBay(code)) sessionStorage.setItem(KEY, JSON.stringify({ code: cleanBay(code), at: now }));
  } catch {
    /* storage blocked: the place can be searched for */
  }
}

/** The place waiting to be opened, once; '' when there is none. */
export function takeBay(now = Date.now()): string {
  try {
    const x = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    sessionStorage.removeItem(KEY);
    return x && now - x.at < KEEP_MS ? cleanBay(x.code) : '';
  } catch {
    return '';
  }
}

/** Where the code at a parking place lands: someone signed in goes on at once, anyone else signs in first. */
@Component({ selector: 'app-uch-bay-link', standalone: true, template: `<p class="pj-sr-only" role="status">Opening the parking place…</p>` })
export class UchBayLinkComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);

  ngOnInit(): void {
    rememberBay(this.route.snapshot.paramMap.get('code') || '');
    this.auth.rememberModule('UCH');
    this.router.navigate(['/modules/uch'], { replaceUrl: true });
  }
}
