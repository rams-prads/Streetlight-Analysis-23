import { Component, computed, effect, input, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { TrlCertificate } from '../../../core/models/trl.model';
import { dateText, moneyWhole } from '../../../shared/format/pj-format';

/**
 * The trade licence as it is printed and displayed in the shop (TRL-T01): the city's seal, the licence number, who holds it
 * for what and where, the dates, any conditions, and a code anyone can scan to check it is genuine on the public page.
 * Licences worked out on the sample rates print SAMPLE across them.
 */
@Component({
  selector: 'app-trl-certificate',
  standalone: true,
  template: `
    @let c = cert();
    <div class="trl-cert ptx-print-area" role="document" [attr.aria-label]="'Trade licence ' + c.licenceNo">
      <svg class="trl-guil top" viewBox="0 0 600 12" preserveAspectRatio="none" aria-hidden="true"><path [attr.d]="wave"></path><path class="two" [attr.d]="wave" transform="translate(4 0)"></path></svg>
      <svg class="trl-guil bottom" viewBox="0 0 600 12" preserveAspectRatio="none" aria-hidden="true"><path [attr.d]="wave"></path><path class="two" [attr.d]="wave" transform="translate(4 0)"></path></svg>
      <div class="trl-cert-frame">
        <header class="trl-cert-head">
          <svg class="trl-seal" viewBox="0 0 60 60" aria-hidden="true">
            <circle cx="30" cy="30" r="28"></circle><circle cx="30" cy="30" r="23" class="thin"></circle>
            <path d="M18 26 30 18l12 8z M20 28.5h20 M22.5 29v10 M27.5 29v10 M32.5 29v10 M37.5 29v10 M19 41h22 M17 44h26"></path>
          </svg>
          <div><b>{{ c.city }}</b><small>{{ c.title }}</small></div>
        </header>
        <h2 class="trl-cert-name">{{ c.tradeName }}</h2>
        <p class="trl-cert-no">Licence number <b class="pj-mono">{{ c.licenceNo }}</b></p>
        <dl class="trl-cert-list">
          <dt>Licensee</dt><dd>{{ c.licensee }}</dd>
          <dt>Trade</dt><dd>{{ c.trade }}@if (c.partOfBuilding) {, in part of a building}</dd>
          <dt>Place</dt><dd>{{ c.place }}</dd>
          <dt>Licensed for</dt><dd>{{ c.licensedFor }}</dd>
          <dt>Fee paid</dt><dd>{{ money(c.feePaid) }}@if (c.lateFee) {, with {{ money(c.lateFee) }} late fee}@if (c.receiptNo) {, receipt <span class="pj-mono">{{ c.receiptNo }}</span>}</dd>
          <dt>Issued</dt><dd>{{ date(c.issuedOn) }}, {{ c.how }}</dd>
        </dl>
        @if (c.conditions.length) {
          <div class="trl-cert-cond"><b>Conditions</b><ol>@for (x of c.conditions; track $index) { <li>{{ x }}</li> }</ol></div>
        }
        <div class="trl-cert-valid">
          <div class="trl-cert-till">Valid from {{ date(c.validFrom) }} to<b>{{ longDate(c.validTo) }}</b><small>{{ c.display }}</small></div>
          @if (qr()) { <img class="trl-cert-qr" [src]="qr()" width="112" height="112" alt="Code to check this licence on the city's website" /> }
        </div>
        <p class="trl-cert-sign">Issued under the authority of the {{ c.signerTitle }}. This licence is issued electronically and needs no signature.</p>
        @if (c.sample) { <div class="trl-cert-sample" aria-hidden="true">SAMPLE</div> }
      </div>
    </div>
    @if (c.sample) { <p class="trl-note no-print">Worked out on the sample rates, so the licence says SAMPLE. The council's notified rates remove it.</p> }
  `,
})
export class TrlCertificateComponent {
  readonly cert = input.required<TrlCertificate>();
  readonly qr = signal('');
  readonly money = moneyWhole;
  readonly date = dateText;
  /** A gentle wave for the guilloche border. */
  readonly wave = Array.from({ length: 75 }, (_, i) => `M${i * 8} 6q2 -5 4 0t4 0`).join('');

  /** The public page that checks this licence: on this site, for this city. */
  readonly checkUrl = computed(() => {
    const c = this.cert();
    return `${window.location.origin}/public/licence/${encodeURIComponent(c.licenceNo)}?tenant=${encodeURIComponent(c.tenantId)}`;
  });

  constructor() {
    effect(() => {
      const url = this.checkUrl();
      QRCode.toDataURL(url, { margin: 1, width: 224 }).then((d) => this.qr.set(d)).catch(() => this.qr.set(''));
    });
  }

  /** "31 March 2027". */
  longDate(value: string | null): string {
    if (!value) return '';
    const d = new Date(`${value}T00:00:00`);
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
  }
}
