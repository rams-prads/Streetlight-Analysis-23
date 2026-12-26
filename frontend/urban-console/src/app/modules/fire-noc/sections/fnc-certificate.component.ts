import { Component, Input, OnInit, inject, output, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { FncService } from '../../../core/services/fnc.service';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncApplication, dayText, errorText, gradeText, kindText } from '../fnc-utils';

/**
 * The Fire NOC certificate (FNC-N10), ready to print. Its QR opens the public check (/fnc/verify), so anyone can see the NOC is
 * genuine and still valid without signing in.
 */
@Component({
  selector: 'app-fnc-certificate',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (error()) {
      <pj-error-state [heading]="error()" (retry)="load()" />
    } @else if (a(); as a) {
      <div class="pj-btn-row no-print fnc-cert-bar">
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="back.emit()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back to the register</button>
        <button type="button" class="pj-btn pj-btn-main" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button>
      </div>
      <article class="fnc-cert">
        <header class="fnc-cert-head">
          <span class="fnc-cert-seal"><app-icon name="ri-fire-line" [size]="30"></app-icon></span>
          <div>
            <p class="fnc-cert-org">{{ frame.cityName() }}, Fire Safety Cell</p>
            <h1>Fire No Objection Certificate</h1>
            <p class="fnc-cert-kind">{{ kindText(a.kind) }}</p>
          </div>
        </header>
        <div class="fnc-cert-body">
          <div>
            <p class="fnc-cert-lead">{{ a.inspectedAt ? 'This certifies that the fire safety measures at the premises below were inspected and found in order.' : 'The fire plan of the building below meets the building code, and there is no objection to building it. A final NOC is needed before anyone moves in.' }}</p>
            <dl class="fnc-cert-facts">
              <div><dt>Certificate number</dt><dd class="pj-mono">{{ a.certificateNo }}</dd></div>
              <div><dt>Premises</dt><dd>{{ a.buildingName }}<br />{{ a.address }}</dd></div>
              <div><dt>Use</dt><dd>{{ a.occupancyEn }} · {{ a.heightM }} m, {{ a.floors }} {{ a.floors === 1 ? 'floor' : 'floors' }} · up to {{ a.occupants }} people</dd></div>
              @if ((a.plan?.blocks?.length || 0) > 1) { <div><dt>Blocks</dt><dd>{{ blockNames(a) }}</dd></div> }
              <div><dt>Risk grade</dt><dd>{{ gradeText(a.riskGrade) }} ({{ a.riskScore }} points)</dd></div>
              <div><dt>Issued to</dt><dd>{{ a.applicantName }}</dd></div>
              <div><dt>Issued on</dt><dd>{{ dayText(a.issuedAt) }}</dd></div>
              <div><dt>Valid until</dt><dd><strong>{{ dayText(a.validUntil) }}</strong></dd></div>
            </dl>
          </div>
          <figure class="fnc-cert-qr">
            @if (qr()) { <img [src]="qr()" alt="QR code to check this certificate" width="148" height="148" /> }
            <figcaption>Scan to check it is genuine<br /><span class="pj-mono">{{ a.verifyCode }}</span></figcaption>
          </figure>
        </div>
        <section class="fnc-cert-checks">
          @if (a.inspectedAt) {
            <h2>Measures checked at the joint inspection on {{ dayText(a.inspectedAt) }}</h2>
            <ul>@for (c of a.checklist; track c.code) { <li>✓ {{ c.en }}</li> }@for (t of a.tests || []; track t.code) { <li>✓ {{ t.en }}{{ t.reading != null ? ', ' + t.reading + ' ' + (t.unit || '') : '' }}</li> }</ul>
          } @else {
            <h2>Measures to be in place when the building is finished</h2>
            <ul>@for (c of a.checklist; track c.code) { <li>{{ c.en }}</li> }</ul>
          }
        </section>
        <footer class="fnc-cert-foot">
          <div><span class="fnc-cert-sign">{{ a.issuedByName }}</span><span>Issuing officer</span></div>
          <p>Keep the measures in working order. The NOC must be renewed before it expires, and is void if the building's use, height or storage changes.</p>
        </footer>
      </article>
    } @else {
      <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="50%" /><pj-skeleton width="80%" /></div>
    }
  `,
})
export class FncCertificateComponent implements OnInit {
  @Input() appNo = '';
  readonly back = output<void>();
  private fnc = inject(FncService);
  readonly frame = inject(FrameContextService);
  readonly a = signal<FncApplication | null>(null);
  readonly qr = signal('');
  readonly error = signal('');
  readonly kindText = kindText;
  readonly gradeText = gradeText;
  readonly dayText = dayText;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.error.set('');
    this.fnc.get<FncApplication>(`/applications/${this.appNo}`).subscribe({
      next: (a) => {
        if (!a.certificateNo) {
          this.error.set('This application has no certificate yet');
          return;
        }
        this.a.set(a);
        QRCode.toDataURL(`${this.fnc.baseUrl}/verify/${a.verifyCode}`, { margin: 1, width: 296 }).then((u) => this.qr.set(u));
      },
      error: (e) => this.error.set(errorText(e)),
    });
  }

  blockNames(a: FncApplication): string {
    return (a.plan?.blocks || []).map((b) => b.name).join(', ');
  }

  print(): void {
    window.print();
  }
}
