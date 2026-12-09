import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import * as QRCode from 'qrcode';
import { TrlVendor } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, PjTone, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/**
 * One street vendor (TRL-T22, T24): the certificate of vending as the ID card the vendor carries, with a code anyone can scan
 * to check it, and every warning, fine, seizure and appeal. A vendor waiting in a zone free to vend with a spot gets it here.
 */
@Component({
  selector: 'app-trl-vendor',
  standalone: true,
  imports: [IconComponent, ConfirmationComponent, SidePanelComponent, SkeletonComponent, TagComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="v()?.name || 'Vendor'" (closed)="closed.emit()">
      @if (v()) { <pj-tag pjPanelTag [tone]="tone()">{{ v()!.statusText }}</pj-tag> }
      @if (v(); as k) {
        <div class="trl-panel">
          <p class="trl-note">Survey <span class="pj-mono">{{ k.surveyNo }}</span>, {{ k.surveyYear }}. {{ k.goods }}, {{ k.kindText.toLowerCase() }}.
            @if (k.mobile) { Mobile {{ k.mobile }}. }</p>

          @if (done()) { <pj-confirmation heading="Certificate issued" refLabel="Certificate" [reference]="k.covNo || ''"><p>{{ done() }}</p></pj-confirmation> }

          @if (k.status === 'CERTIFIED') {
            <div class="trl-idcard ptx-print-area" role="img" [attr.aria-label]="'Certificate of vending ' + k.covNo + ', ' + k.name">
              <div class="trl-idcard-band"><b>Certificate of vending</b><span class="pj-mono">{{ k.covNo }}</span></div>
              <div class="trl-idcard-body">
                <div class="trl-idcard-face" aria-hidden="true"><app-icon name="ri-user-3-line" [size]="40"></app-icon></div>
                <dl>
                  <dt>Vendor</dt><dd>{{ k.name }}</dd>
                  <dt>Goods</dt><dd>{{ k.goods }}, {{ k.kind === 'MOBILE' ? 'moving' : k.kind === 'TIME_SHARED' ? 'shared spot' : 'fixed spot' }}</dd>
                  <dt>Zone and spot</dt><dd>{{ k.zone?.name }}, spot {{ k.spotNo }}</dd>
                  <dt>Hours</dt><dd>{{ k.zone?.hours }}</dd>
                  <dt>Valid to</dt><dd>{{ date(k.validTo) }}</dd>
                </dl>
                @if (qr()) { <img class="trl-idcard-qr" [src]="qr()" alt="Code to check this certificate" width="88" height="88" /> }
              </div>
              <div class="trl-idcard-foot">{{ k.city }}<span>{{ k.signerTitle }}</span></div>
            </div>
            <p><button type="button" class="pj-btn pj-btn-secondary" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print the ID card</button></p>
          } @else if (k.status === 'WAITING') {
            <p class="trl-now-line">Number {{ k.waitingRank }} on the waiting list for {{ k.zone?.name }}.</p>
            @if (canManage() && k.zone?.kind === 'FREE') {
              <p><button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="certify()">Give a spot and the certificate</button></p>
            } @else if (k.zone?.kind === 'RESTRICTED') {
              <p class="trl-note">Spots in this zone go by lottery when one is free.</p>
            }
          } @else if (k.notEligibleReason) {
            <p class="trl-now-line">Not eligible: {{ k.notEligibleReason.toLowerCase() }}.</p>
          }

          @if (k.actions.length) {
            <h3 class="trl-h3">Warnings, fines and seizures</h3>
            <ol class="trl-events">
              @for (a of k.actions; track a.refNo) {
                <li><time [attr.datetime]="a.on">{{ date(a.on) }}</time>
                  <span>{{ a.kindText }}{{ a.amount ? ' of ' + money(a.amount) : '' }}: {{ a.reason }}. <span class="trl-muted">{{ statusText(a.status) }}</span></span></li>
              }
            </ol>
          }
          @if (k.disputes.length) {
            <h3 class="trl-h3">Appeals</h3>
            <ol class="trl-events">
              @for (d of k.disputes; track d.filedOn) { <li><time [attr.datetime]="d.filedOn">{{ date(d.filedOn) }}</time><span>{{ d.about }}{{ d.caseRef ? ', ' + d.caseRef : '' }}</span></li> }
            </ol>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="200px" /></div>
      }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlVendorComponent {
  readonly open = input(false);
  readonly vendorNo = input.required<string>();
  readonly tenantId = input<string>('');
  readonly permissions = input<string[]>([]);
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly v = signal<TrlVendor | null>(null);
  readonly qr = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal('');
  readonly date = dateText;
  readonly money = moneyWhole;

  readonly canManage = computed(() => this.permissions().includes('vending.manage'));
  readonly tone = computed<PjTone>(() => ({ CERTIFIED: 'done', WAITING: 'pending', NOT_ELIGIBLE: 'neutral', CANCELLED: 'problem' } as Record<string, PjTone>)[this.v()?.status ?? 'WAITING']);

  constructor() {
    effect(() => {
      const open = this.open();
      const no = this.vendorNo();
      untracked(() => {
        if (!open || !no) return;
        this.v.set(null);
        this.qr.set('');
        this.problem.set('');
        this.done.set('');
        this.load(no);
      });
    });
  }

  private load(no: string): void {
    this.trl.get<TrlVendor>(`/vending/vendors/${encodeURIComponent(no)}`).subscribe({
      next: (k) => {
        this.v.set(k);
        if (k.covNo) {
          const url = `${window.location.origin}/public/licence/${encodeURIComponent(k.covNo)}?tenant=${encodeURIComponent(this.tenantId())}`;
          QRCode.toDataURL(url, { margin: 1, width: 176 }).then((d) => this.qr.set(d)).catch(() => this.qr.set(''));
        }
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  statusText(s: string): string {
    return { DUE: 'Not paid', PAID: 'Paid', WAIVED: 'Waived', HELD: 'Goods in the store', RETURNED: 'Goods returned', DONE: '' }[s] ?? s;
  }

  certify(): void {
    const k = this.v();
    if (!k) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ vendor: TrlVendor; message: string }>(`/vending/vendors/${encodeURIComponent(k.surveyNo)}/certify`).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.done.set(r.message);
        this.load(r.vendor.covNo || k.surveyNo);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  print(): void {
    document.body.classList.add('ptx-printing');
    window.print();
    document.body.classList.remove('ptx-printing');
  }
}
