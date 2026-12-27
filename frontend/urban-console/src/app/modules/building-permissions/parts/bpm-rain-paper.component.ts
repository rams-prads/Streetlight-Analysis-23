import { Component, effect, inject, input, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { BpmRain, m3, partText } from '../bpm-site';
import { checkLink, dayText, sqm } from '../bpm-utils';

/** The rainwater harvesting certificate, ready to print, with a code anyone can scan to check it. */
@Component({
  selector: 'app-bpm-rain-paper',
  standalone: true,
  imports: [IconComponent],
  template: `
    @let r = rain();
    <article class="fnc-cert bpm-cert">
      <header class="fnc-cert-head">
        <span class="fnc-cert-seal"><app-icon name="ri-drop-line" [size]="30"></app-icon></span>
        <div><p class="fnc-cert-org">{{ frame.cityName() }}, Town Planning Section</p><h1>Rainwater Harvesting Certificate</h1><p class="fnc-cert-kind">Inspected at the building and found working</p></div>
      </header>
      <div class="fnc-cert-body">
        <div>
          <p class="fnc-cert-lead">This certifies that rain falling on the roof below is led into the ground or kept for use.</p>
          <dl class="fnc-cert-facts">
            <div><dt>Certificate number</dt><dd class="pj-mono">{{ r.certificateNo }}</dd></div>
            <div><dt>Building</dt><dd>{{ address() || r.address }}</dd></div>
            @if (r.upin) { <div><dt>Property</dt><dd class="pj-mono">{{ r.upin }}</dd></div> }
            <div><dt>Structure</dt><dd>@for (p of (r.built?.length ? r.built : r.parts) || []; track $index) { {{ part(p) }}<br /> }With a first-flush device</dd></div>
            <div><dt>Holds</dt><dd>{{ cubic(r.holdsM3) }}, for a roof of {{ size(r.roofSqm) }}</dd></div>
            <div><dt>Goes into the ground</dt><dd>About {{ cubic(r.rechargeM3) }} a year</dd></div>
            <div><dt>Certified by</dt><dd>{{ r.engineerName }}, {{ r.engineerLicence }}</dd></div>
            <div><dt>Issued to</dt><dd>{{ owner() || r.ownerName }}</dd></div>
            <div><dt>Issued on</dt><dd>{{ day(r.issuedAt) }}</dd></div>
            <div><dt>Good until</dt><dd><strong>{{ day(r.validTo) }}</strong></dd></div>
          </dl>
        </div>
        <figure class="fnc-cert-qr">@if (qr()) { <img [src]="qr()" alt="QR code to check this certificate" width="148" height="148" /> }<figcaption>Scan to check it is genuine<br /><span class="pj-mono">{{ r.verifyCode }}</span></figcaption></figure>
      </div>
      <footer class="fnc-cert-foot"><div><span class="fnc-cert-sign">{{ r.inspectedBy }}</span><span>Inspected for the city</span></div><p>@if (r.seal) { Sealed by the city, <span class="pj-mono">{{ r.seal }}</span>. }Clean it before the rains every year. The certificate stops if the structure is found not working.</p></footer>
    </article>
  `,
  styles: `:host { display: block; }`,
})
export class BpmRainPaperComponent {
  readonly rain = input.required<BpmRain>();
  readonly owner = input('');
  readonly address = input('');
  readonly frame = inject(FrameContextService);
  private auth = inject(KeycloakAuthService);
  readonly qr = signal('');
  readonly part = partText;
  readonly cubic = m3;
  readonly size = sqm;
  readonly day = dayText;

  constructor() {
    effect(() => {
      const code = this.rain().verifyCode;
      if (code) QRCode.toDataURL(checkLink(this.auth.getSubTenantId() || this.auth.getTenantId(), code), { margin: 1, width: 296 }).then((u) => this.qr.set(u));
    });
  }
}
