import { Component, effect, input, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { bayUrl } from '../bay-link';

/** Labels to print and fix at each parking place (SRS UCH-FR-018): a driver scans one and that place opens on their phone, to pay from there. */
@Component({
  selector: 'app-uch-bay-labels',
  standalone: true,
  template: `
    @for (p of places(); track p.code) {
      <figure class="uch-label">
        @if (codes()[p.code]; as src) { <img [src]="src" [alt]="'QR code for ' + p.name" width="132" height="132" /> } @else { <span class="uch-label-wait" aria-hidden="true"></span> }
        <figcaption><b lang="te">పార్కింగ్‌కు చెల్లించడానికి స్కాన్ చేయండి</b><b>Scan to pay for parking</b><span>{{ p.name }}</span><span class="pj-mono">{{ p.code }}</span></figcaption>
      </figure>
    }
  `,
  host: { class: 'uch-labels' },
})
export class UchBayLabelsComponent {
  readonly places = input.required<{ code: string; name: string }[]>();
  readonly codes = signal<Record<string, string>>({});

  constructor() {
    effect(() => {
      Promise.all(this.places().map(async (p) => [p.code, await QRCode.toDataURL(bayUrl(p.code), { margin: 1, width: 264, errorCorrectionLevel: 'M' })] as const)).then((all) => this.codes.set(Object.fromEntries(all)));
    });
  }
}
