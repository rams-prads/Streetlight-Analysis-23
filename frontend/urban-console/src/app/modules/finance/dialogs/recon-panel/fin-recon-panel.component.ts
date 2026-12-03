import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinReconciliation } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { day, errorText, reconTag, saveBlob, signed, who } from '../../fin-utils';

/** One reconciliation: its figures and outstanding items as signed, approving or sending it back, and the export. */
@Component({
  selector: 'app-fin-recon-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="rec()?.number || 'Reconciliation'" (closed)="closed.emit()">
      @if (rec(); as r) { <pj-tag pjPanelTag [tone]="tag(r.status).tone">{{ tag(r.status).text }}</pj-tag> }
      <div class="fin-panel">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (rec(); as r) {
          @if (r.booksChanged) { <p class="fin-problem">The books or matches for this date have changed since it was prepared.</p> }
          <pj-summary-list [rows]="rows()" />
          @if (r.figures; as f) {
            @if (f.entries.length) {
              <h3 class="fin-subhead">In the books, not on the statement</h3>
              <ul class="fin-panel-lines">
                @for (x of f.entries; track x.id) { <li><div><b>{{ x.narration }}</b><span class="pj-cell-sub">{{ date(x.date) }} · {{ x.voucherNo }}</span></div><div class="fin-panel-amount">{{ signed(x.amount) }}</div></li> }
              </ul>
            }
            @if (f.lines.length) {
              <h3 class="fin-subhead">On the statement, not in the books</h3>
              <ul class="fin-panel-lines">
                @for (x of f.lines; track x.id) { <li><div><b>{{ x.description }}</b><span class="pj-cell-sub">{{ date(x.date) }}</span></div><div class="fin-panel-amount">{{ signed(x.amount) }}</div></li> }
              </ul>
            }
          }
          <p><button type="button" class="pj-link" (click)="export()">Download this reconciliation</button></p>
          @if (r.blocker) { <p class="fin-note">{{ r.blocker }}</p> }
          @if (refusing()) {
            <form class="fin-ask" id="fin-recon-back" (submit)="$event.preventDefault(); decide('reject')" novalidate>
              <pj-field label="Why it goes back"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
            </form>
          }
        } @else if (!problem()) { <pj-skeleton shape="block" height="10rem" /> }
      </div>
      <div pjPanelFoot class="fin-foot">
        @if (refusing()) {
          <button type="submit" form="fin-recon-back" class="pj-btn pj-btn-main" [disabled]="busy()">Send it back</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="refusing.set(false)">Go back</button>
        } @else {
          @if (rec()?.canApprove) {
            <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="decide('approve')">Approve</button>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="refusing.set(true)">Send back</button>
          }
          @if (rec()?.canWithdraw) { <button type="button" class="pj-btn pj-btn-secondary" (click)="refusing.set(true)">Take it back</button> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinReconPanelComponent {
  readonly recId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();

  private fin = inject(FinService);
  readonly rec = signal<FinReconciliation | null>(null);
  readonly refusing = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  reason = '';
  tag = reconTag;
  signed = signed;
  date = day;

  readonly rows = computed<PjSummaryRow[]>(() => {
    const r = this.rec();
    const f = r?.figures;
    if (!r || !f) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Bank account', value: r.bankLabel }, { label: 'As at', value: day(r.asOf) }, { label: 'Balance in the books', value: moneyExact(f.bookBalance) },
      { label: 'Deposits not credited', value: moneyExact(f.depositsNotCredited) }, { label: 'Payments not presented', value: moneyExact(f.paymentsNotPresented) },
      { label: 'Credits not in books', value: moneyExact(f.bankCreditsNotBooked) }, { label: 'Debits not in books', value: moneyExact(f.bankDebitsNotBooked) },
      { label: 'Balance on statement', value: moneyExact(f.statementBalance) }, { label: 'Prepared by', value: who(r.preparedBy) },
    ];
    if (r.decidedBy) rows.push({ label: r.status === 'APPROVED' ? 'Approved by' : 'Sent back by', value: who(r.decidedBy) });
    if (r.remark) rows.push({ label: 'Remark', value: r.remark });
    return rows;
  });

  constructor() {
    effect(() => {
      const id = this.recId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.rec.set(null);
        this.refusing.set(false);
        this.problem.set('');
        this.reason = '';
        this.load();
      });
    });
  }

  private load(): void {
    this.fin.get<FinReconciliation>(`/recon/reconciliations/${this.recId()}`).subscribe({ next: (r) => this.rec.set(r), error: (e) => this.problem.set(errorText(e)) });
  }

  decide(what: 'approve' | 'reject'): void {
    if (what === 'reject' && this.reason.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post(`/recon/reconciliations/${this.recId()}/${what}`, what === 'reject' ? { reason: this.reason } : {}).subscribe({
      next: () => {
        this.busy.set(false);
        this.refusing.set(false);
        this.load();
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  export(): void {
    this.fin.download(`/recon/reconciliations/${this.recId()}/export`).subscribe({
      next: (b) => saveBlob(b, `${this.rec()!.number}.csv`),
      error: (e) => this.problem.set(errorText(e)),
    });
  }
}
