import { Component, OnDestroy, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import * as QRCode from 'qrcode';
import { TrlVendor } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, PjTone, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { Ask, AskDialogComponent } from '../../../../shared/register';
import { rupees } from '../../shared/trl-total.component';
import { counterAsk, nomineeAsk, passOnAsk } from '../../trl-steps';
import { errorText } from '../../trl-utils';

/**
 * One street vendor (TRL-T22, T24): the certificate of vending as the ID card the vendor carries, with a code anyone can scan
 * to check it, and every warning, fine, seizure and appeal. A vendor waiting in a zone free to vend with a spot gets it here.
 */
@Component({
  selector: 'app-trl-vendor',
  standalone: true,
  imports: [AskDialogComponent, IconComponent, ConfirmationComponent, SidePanelComponent, SkeletonComponent, TagComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open() && !asking()" [heading]="v()?.name || 'Vendor'" (closed)="closed.emit()">
      @if (v()) { <pj-tag pjPanelTag [tone]="tone()">{{ v()!.statusText }}</pj-tag> }
      @if (v(); as k) {
        <div class="trl-panel">
          <p class="trl-note">Survey <span class="pj-mono">{{ k.surveyNo }}</span>, {{ k.surveyYear }}. {{ k.goods }}, {{ k.kindText.toLowerCase() }}.
            @if (k.mobile) { Mobile {{ k.mobile }}. }</p>

          @if (done()) { <pj-confirmation [heading]="doneAs()" refLabel="Certificate" [reference]="k.covNo || ''"><p>{{ done() }}</p></pj-confirmation> }

          @if (k.status === 'CERTIFIED') {
            <div class="trl-idcard ptx-print-area" role="img" [attr.aria-label]="'Certificate of vending ' + k.covNo + ', ' + k.name">
              <div class="trl-idcard-band"><b>Certificate of vending</b><span class="pj-mono">{{ k.covNo }}</span></div>
              <div class="trl-idcard-body">
                <div class="trl-idcard-face" aria-hidden="true">@if (face()) { <img [src]="face()" alt="" /> } @else { <app-icon name="ri-user-3-line" [size]="40"></app-icon> }</div>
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
            @if (k.renewal.canRenew && canCollect()) {
              <p class="trl-now-line">It can be renewed to {{ date(k.renewal.validTo) }} for {{ rupees(k.renewal.total || 0) }}{{ k.renewal.gst ? ', GST included' : '' }}.</p>
              <p><button type="button" class="pj-btn pj-btn-main" (click)="renew(k)">Renew the certificate</button></p>
            } @else if (k.renewal.reason) { <p class="trl-note">{{ k.renewal.reason }}</p> }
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

          @if (k.survey; as f) {
            <h3 class="trl-h3">Counted in the street</h3>
            @if (face() && k.status !== 'CERTIFIED') { <img class="trl-vendor-photo" [src]="face()" [alt]="'Photo of ' + k.name" /> }
            <p class="trl-note">On {{ date(f.countedOn) }}{{ f.place ? ', at ' + f.place : '' }}{{ f.timing ? ', ' + f.timing : '' }}.{{ f.sinceYear ? ' Vending here since ' + f.sinceYear + '.' : '' }}</p>
          }
          <h3 class="trl-h3">Nominee</h3>
          <p class="trl-note">{{ k.nominee ? k.nominee.name + ', the vendor’s ' + k.nominee.relationText.toLowerCase() + '.' : 'Nobody is recorded to carry on if the vendor cannot.' }}
            @if (canManage()) { <button type="button" class="pj-link" (click)="asking.set(nominee(k))">{{ k.nominee ? 'Change' : 'Record a nominee' }}</button> }</p>
          @if (canManage() && k.nominee && k.status === 'CERTIFIED') { <p><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(passOn(k))">Pass the certificate on</button></p> }
          @if (k.renewals.length) {
            <h3 class="trl-h3">Renewed and passed on</h3>
            <ol class="trl-events">
              @for (x of k.renewals; track $index) {
                <li><time [attr.datetime]="x.on">{{ date(x.on) }}</time><span>{{ x.toNominee ? 'Passed on from ' + x.oldName : 'Renewed to ' + date(x.to) }}{{ x.receiptNo ? ', ' + rupees(x.fee) + ', receipt ' + x.receiptNo : '' }}</span></li>
              }
            </ol>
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
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="trl.forms" (closed)="answered($event)" /> }
  `,
})
export class TrlVendorComponent implements OnDestroy {
  readonly open = input(false);
  readonly vendorNo = input.required<string>();
  readonly tenantId = input<string>('');
  readonly permissions = input<string[]>([]);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly trl = inject(TrlService);
  readonly asking = signal<Ask | null>(null);
  readonly doneAs = signal('Certificate issued');
  readonly face = signal('');
  readonly nominee = nomineeAsk;
  readonly passOn = passOnAsk;
  readonly rupees = rupees;
  readonly canCollect = computed(() => this.permissions().includes('counter.collect'));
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
        this.asking.set(null);
        this.load(no);
      });
    });
  }

  renew(k: TrlVendor): void {
    this.asking.set(counterAsk('Renew the certificate', `/vending/vendors/${encodeURIComponent(k.covNo!)}/renew`, k.renewal.total || 0, `${k.name}, ${k.covNo}, to ${dateText(k.renewal.validTo)}.`));
  }

  answered(r: { text: string; answer: { vendor: TrlVendor; receiptNo?: string } } | null): void {
    const asked = this.asking();
    this.asking.set(null);
    if (!r) return;
    this.doneAs.set(r.answer.receiptNo ? 'Certificate renewed' : asked?.path.toString().endsWith('/pass-on') ? 'Certificate passed on' : 'Nominee saved');
    this.done.set(r.text);
    this.load(r.answer.vendor.covNo || r.answer.vendor.surveyNo);
    this.changed.emit();
  }

  private dropFace(): void {
    if (this.face()) URL.revokeObjectURL(this.face());
    this.face.set('');
  }

  private load(no: string): void {
    this.trl.get<TrlVendor>(`/vending/vendors/${encodeURIComponent(no)}`).subscribe({
      next: (k) => {
        this.v.set(k);
        this.dropFace();
        if (k.survey?.hasPhoto) {
          this.trl.blob(`/vending/vendors/${encodeURIComponent(k.surveyNo)}/photo`).subscribe({ next: (b) => { if (this.v()?.id === k.id) this.face.set(URL.createObjectURL(b)); }, error: () => undefined });
        }
        if (k.covNo) {
          const url = `${window.location.origin}/public/licence/${encodeURIComponent(k.covNo)}?tenant=${encodeURIComponent(this.tenantId())}`;
          QRCode.toDataURL(url, { margin: 1, width: 176 }).then((d) => this.qr.set(d)).catch(() => this.qr.set(''));
        }
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  ngOnDestroy(): void {
    this.dropFace();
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
        this.doneAs.set('Certificate issued');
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
