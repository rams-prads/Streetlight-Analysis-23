import { Component, Input, OnInit, inject, output, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { BpmService } from '../../../core/services/bpm.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmApplication, dayText, errorText, routeText, sqm } from '../bpm-utils';

/**
 * The building permit (BPM-B11) and, once issued, the occupancy certificate (BPM-B16), ready to print. The QR opens the public
 * check (/bpm/verify), so a buyer, bank or neighbour can see the permit is genuine without signing in.
 */
@Component({
  selector: 'app-bpm-permit',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (error()) {
      <pj-error-state [heading]="error()" (retry)="load()" />
    } @else if (a(); as a) {
      <div class="pj-btn-row no-print fnc-cert-bar">
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="back.emit()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back</button>
        <button type="button" class="pj-btn pj-btn-main" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button>
      </div>
      @if (a.ocNo) {
        <article class="fnc-cert bpm-cert">
          <header class="fnc-cert-head">
            <span class="fnc-cert-seal"><app-icon name="ri-home-smile-line" [size]="30"></app-icon></span>
            <div>
              <p class="fnc-cert-org">Greater Warangal Municipal Corporation · Town Planning Section</p>
              <h1>Occupancy Certificate</h1>
              <p class="fnc-cert-kind">The building may be occupied</p>
            </div>
          </header>
          <div class="fnc-cert-body">
            <div>
              <p class="fnc-cert-lead">This certifies that the building below was built as permitted and checked at every stage.</p>
              <dl class="fnc-cert-facts">
                <div><dt>Certificate number</dt><dd class="pj-mono">{{ a.ocNo }}</dd></div>
                <div><dt>Building permit</dt><dd class="pj-mono">{{ a.permitNo }}</dd></div>
                <div><dt>Building</dt><dd>{{ a.projectName }}<br />{{ a.address }}</dd></div>
                <div><dt>Use</dt><dd>{{ a.useEn }} · {{ a.heightM }} m, {{ a.floors }} floors · {{ sqm(a.builtUpSqm) }}</dd></div>
                <div><dt>Issued to</dt><dd>{{ a.applicantName }}</dd></div>
                <div><dt>Issued on</dt><dd><strong>{{ dayText(a.ocIssuedAt) }}</strong></dd></div>
              </dl>
            </div>
            <figure class="fnc-cert-qr">
              @if (qr()) { <img [src]="qr()" alt="QR code to check this certificate" width="148" height="148" /> }
              <figcaption>Scan to check it is genuine<br /><span class="pj-mono">{{ a.verifyCode }}</span></figcaption>
            </figure>
          </div>
          <section class="fnc-cert-checks">
            <h2>Stage inspections</h2>
            <ul>@for (s of a.stages; track s.stage) { <li>✓ {{ s.en }}, {{ dayText(s.at) }}: {{ s.deviationPct > 0 ? '+' : '' }}{{ s.deviationPct }}% against the plan</li> }</ul>
          </section>
          <footer class="fnc-cert-foot">
            <div><span class="fnc-cert-sign">{{ a.approvedByName }}</span><span>Town Planning Officer</span></div>
            <p>Water, sewer and power connections may now be given. Any later change to the building needs fresh permission.</p>
          </footer>
        </article>
      }
      <article class="fnc-cert bpm-cert">
        <header class="fnc-cert-head">
          <span class="fnc-cert-seal"><app-icon name="ri-file-shield-2-line" [size]="30"></app-icon></span>
          <div>
            <p class="fnc-cert-org">Greater Warangal Municipal Corporation · Town Planning Section</p>
            <h1>Building Permit</h1>
            <p class="fnc-cert-kind">{{ routeText(a.route) }} under the TS-bPASS Act, 2020</p>
          </div>
        </header>
        <div class="fnc-cert-body">
          <div>
            <p class="fnc-cert-lead">Permission is given to build as described below, following the approved plan.</p>
            <dl class="fnc-cert-facts">
              <div><dt>Permit number</dt><dd class="pj-mono">{{ a.permitNo }}</dd></div>
              <div><dt>Site</dt><dd>{{ a.projectName }}<br />{{ a.address }}@if (a.surveyNo) { · {{ a.surveyNo }} }</dd></div>
              <div><dt>Plot</dt><dd>{{ sqm(a.plotSqm) }} · {{ a.zoneEn }} zone · {{ a.roadWidthM }} m road</dd></div>
              <div><dt>Building</dt><dd>{{ a.useEn }} · {{ a.heightM }} m, {{ a.floors }} floors{{ a.cellars ? ' and ' + a.cellars + ' cellar' : '' }}</dd></div>
              <div><dt>Areas</dt><dd>{{ sqm(a.groundCoverSqm) }} footprint · {{ sqm(a.builtUpSqm) }} built up · {{ a.parkingSlots }} parking</dd></div>
              <div><dt>Setbacks</dt><dd>front {{ a.setbackFrontM }} m · rear {{ a.setbackRearM }} m · sides {{ a.setbackSideM }} m</dd></div>
              <div><dt>Issued to</dt><dd>{{ a.applicantName }}</dd></div>
              <div><dt>Issued on</dt><dd>{{ dayText(a.approvedAt) }}</dd></div>
              <div><dt>Valid until</dt><dd><strong>{{ dayText(a.validUntil) }}</strong></dd></div>
            </dl>
          </div>
          <figure class="fnc-cert-qr">
            @if (qr()) { <img [src]="qr()" alt="QR code to check this permit" width="148" height="148" /> }
            <figcaption>Scan to check it is genuine<br /><span class="pj-mono">{{ a.verifyCode }}</span></figcaption>
          </figure>
        </div>
        @if (a.nocs.length) {
          <section class="fnc-cert-checks">
            <h2>No objection certificates</h2>
            <ul>@for (n of a.nocs; track n.code) { <li>✓ {{ n.en }}@if (n.ref) { · {{ n.ref }} }</li> }</ul>
          </section>
        }
        <footer class="fnc-cert-foot">
          <div><span class="fnc-cert-sign">{{ a.approvedByName }}</span><span>{{ a.route === 'SINGLE_WINDOW' ? 'Town Planning Officer' : 'Issued on self-certification' }}</span></div>
          <p>Tell the town planning section before work starts. The building is inspected at plinth and roof level; building more than the plan allows is penalised and may be demolished.</p>
        </footer>
      </article>
    } @else {
      <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="50%" /><pj-skeleton width="80%" /></div>
    }
  `,
})
export class BpmPermitComponent implements OnInit {
  @Input() appNo = '';
  readonly back = output<void>();
  private bpm = inject(BpmService);
  readonly a = signal<BpmApplication | null>(null);
  readonly qr = signal('');
  readonly error = signal('');
  readonly routeText = routeText;
  readonly dayText = dayText;
  readonly sqm = sqm;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.error.set('');
    this.bpm.get<BpmApplication>(`/applications/${this.appNo}`).subscribe({
      next: (a) => {
        if (!a.permitNo || a.status === 'REVOKED') {
          this.error.set(a.status === 'REVOKED' ? 'This permit has been revoked' : 'This application has no permit yet');
          return;
        }
        this.a.set(a);
        QRCode.toDataURL(`${this.bpm.baseUrl}/verify/${a.verifyCode}`, { margin: 1, width: 296 }).then((u) => this.qr.set(u));
      },
      error: (e) => this.error.set(errorText(e)),
    });
  }

  print(): void {
    window.print();
  }
}
