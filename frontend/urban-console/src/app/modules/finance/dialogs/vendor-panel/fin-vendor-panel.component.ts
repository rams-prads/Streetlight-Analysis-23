import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinVendor } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { errorText, vendorTag, who } from '../../fin-utils';

/** One payee: the details as entered, verifying them, and blocking. */
@Component({
  selector: 'app-fin-vendor-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="vendor()?.name || 'Payee'" (closed)="closed.emit()">
      @if (vendor(); as v) { <pj-tag pjPanelTag [tone]="tag(v.status).tone">{{ tag(v.status).text }}</pj-tag> }
      @if (!vendor()) {
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> } @else { <div aria-busy="true"><pj-skeleton shape="block" height="12rem" /></div> }
      } @else if (vendor(); as v) {
        <div class="fin-panel">
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          @if (v.verifyBlocker) { <p class="fin-note">{{ v.verifyBlocker }}</p> }
          @if (v.status === 'PENDING' && v.can?.verify) { <p class="fin-note">Check the PAN, GSTIN and bank account against the documents before verifying.</p> }
          <pj-summary-list [rows]="rows()" />
          @if (blocking()) {
            <form class="fin-ask" id="fin-block" (submit)="$event.preventDefault(); block()" novalidate>
              <pj-field [label]="v.status === 'BLOCKED' ? 'Why can payments start again' : 'Why stop paying this payee'"><input class="pj-input" name="reason" maxlength="300" [(ngModel)]="reason" /></pj-field>
            </form>
          }
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (blocking()) {
          <button type="submit" form="fin-block" class="pj-btn pj-btn-main" [disabled]="busy()">{{ vendor()?.status === 'BLOCKED' ? 'Unblock' : 'Block' }}</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="blocking.set(false)">Go back</button>
        } @else {
          @if (vendor()?.can?.verify) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="verify()">Verify</button> }
          @if (vendor()?.can?.edit) { <button type="button" class="pj-btn pj-btn-secondary" (click)="edit.emit(vendor()!)">Change details</button> }
          @if (vendor()?.can?.block) { <button type="button" class="pj-btn pj-btn-secondary" (click)="blocking.set(true); reason = ''">{{ vendor()?.status === 'BLOCKED' ? 'Unblock' : 'Block' }}</button> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinVendorPanelComponent {
  readonly vendorId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly edit = output<FinVendor>();

  private fin = inject(FinService);
  readonly vendor = signal<FinVendor | null>(null);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly blocking = signal(false);
  reason = '';
  tag = vendorTag;

  readonly rows = computed<PjSummaryRow[]>(() => {
    const v = this.vendor();
    if (!v) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Payee number', value: v.vendorNo, mono: true }, { label: 'Kind', value: v.kindName },
      { label: 'PAN', value: v.pan || 'Not recorded', mono: !!v.pan }, { label: 'GSTIN', value: v.gstin || 'Not recorded', mono: !!v.gstin },
      { label: 'Bank', value: v.hasBank ? `${v.bankName} · ${v.accountNumber} · ${v.ifsc}` : 'No account: paid by cheque only' },
      { label: 'Income tax', value: v.tdsRuleName || 'Not deducted' }, { label: 'GST at source', value: v.gstTds ? 'Deducted' : 'Not deducted' },
    ];
    if (v.mobile) rows.push({ label: 'Mobile', value: v.mobile });
    if (v.email) rows.push({ label: 'Email', value: v.email });
    if (v.address) rows.push({ label: 'Address', value: v.address });
    rows.push({ label: 'Entered by', value: who(v.changedBy) });
    if (v.verifiedBy) rows.push({ label: 'Verified by', value: who(v.verifiedBy) });
    if (v.statusReason) rows.push({ label: 'Reason given', value: v.statusReason });
    return rows;
  });

  constructor() {
    effect(() => {
      const id = this.vendorId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.vendor.set(null);
        this.blocking.set(false);
        this.problem.set('');
        this.fin.get<FinVendor>(`/vendors/${id}`).subscribe({ next: (v) => this.vendor.set(v), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  private act(path: string, body: any): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinVendor>(`/vendors/${this.vendorId()}${path}`, body).subscribe({
      next: (v) => {
        this.busy.set(false);
        this.blocking.set(false);
        this.vendor.set(v);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  verify(): void {
    this.act('/verify', {});
  }

  block(): void {
    if (this.reason.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    this.act('/block', { blocked: this.vendor()!.status !== 'BLOCKED', reason: this.reason });
  }
}
