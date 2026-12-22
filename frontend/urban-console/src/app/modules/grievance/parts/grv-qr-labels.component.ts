import { Component, effect, input, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { GrvAsset } from '../../../core/models/grv.model';
import { labelUrl } from '../scan-utils';

/** Labels to print and stick on (SRS GRV-FR-007): the QR code, what to do with it, and the code in letters for when it is scratched. */
@Component({
  selector: 'app-grv-qr-labels',
  standalone: true,
  template: `
    @for (a of assets(); track a.id) {
      <figure class="grv-label">
        @if (codes()[a.code]; as src) { <img [src]="src" [alt]="'QR code for ' + a.name" width="132" height="132" /> } @else { <span class="grv-label-wait" aria-hidden="true"></span> }
        <figcaption><b>Something wrong? Scan to report it</b><span lang="te">సమస్య ఉందా? స్కాన్ చేసి తెలియజేయండి</span><span>{{ a.name }}</span><b class="pj-mono">{{ a.code }}</b></figcaption>
      </figure>
    }
  `,
  host: { class: 'grv-labels' },
})
export class GrvQrLabelsComponent {
  readonly assets = input.required<GrvAsset[]>();
  readonly codes = signal<{ [code: string]: string }>({});

  constructor() {
    effect(() => {
      const list = this.assets();
      Promise.all(list.map(async (a) => [a.code, await QRCode.toDataURL(labelUrl(a.code), { margin: 1, width: 264, errorCorrectionLevel: 'M' })] as const))
        .then((all) => this.codes.set(Object.fromEntries(all)));
    });
  }
}
