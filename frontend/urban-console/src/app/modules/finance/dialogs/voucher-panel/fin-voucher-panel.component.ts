import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable } from 'rxjs';
import { FinSourceEntry, FinVoucher } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import {
  ConfirmDialogComponent, ConfirmationComponent, ErrorStateComponent, FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent,
  SummaryListComponent, TagComponent,
} from '../../../../shared/ui';
import { SOURCE_NAME, VOUCHER_TYPE, day, errorText, paise, todayIso, voucherTag, who } from '../../fin-utils';

const HISTORY: Record<string, string> = {
  VOUCHER_PREPARED: 'Prepared', VOUCHER_CHANGED: 'Changed', VOUCHER_SENT: 'Sent for approval', VOUCHER_TAKEN_BACK: 'Taken back',
  VOUCHER_POSTED: 'Approved and posted', VOUCHER_REJECTED: 'Sent back', VOUCHER_DISCARDED: 'Discarded',
};

type Asking = 'reject' | 'reverse' | null;

/**
 * One voucher, in the panel from the right: what it is, its lines, its history, and what this person may do with it. Approving
 * asks first, then shows the green confirmation with the voucher number, because posting can only be undone by a reversal.
 */
@Component({
  selector: 'app-fin-voucher-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, TagComponent, SummaryListComponent, SkeletonComponent, ErrorStateComponent, FieldComponent,
    ConfirmDialogComponent, ConfirmationComponent],
  templateUrl: './fin-voucher-panel.component.html',
})
export class FinVoucherPanelComponent {
  readonly voucherId = input<string>('');
  readonly open = input(false);
  readonly closed = output<void>();
  /** Something changed, so the list behind should reload. */
  readonly changed = output<void>();
  readonly edit = output<string>();
  /** Show another voucher in this panel (a reversal, or the original). */
  readonly show = output<string>();

  private fin = inject(FinService);
  readonly voucher = signal<FinVoucher | null>(null);
  readonly failed = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly asking = signal<Asking>(null);
  readonly confirming = signal(false);
  readonly justPosted = signal(false);
  readonly entries = signal<FinSourceEntry[]>([]);
  readonly entriesTotal = signal(0);
  reason = '';
  reversalDate = todayIso();
  readonly today = todayIso();

  money = moneyExact;
  paise = paise;
  tag = voucherTag;

  readonly heading = computed(() => {
    const v = this.voucher();
    return v ? v.voucherNo || `Draft ${v.draftNo}` : 'Voucher';
  });

  readonly rows = computed<PjSummaryRow[]>(() => {
    const v = this.voucher();
    if (!v) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Amount', value: moneyExact(v.total) },
      { label: 'Kind', value: v.isReversal ? 'Reversal' : VOUCHER_TYPE[v.voucherType] },
      { label: 'Date', value: day(v.voucherDate) },
      { label: 'Fund', value: v.fundName },
      { label: 'What it is for', value: v.narration },
    ];
    if (v.reference) rows.push({ label: 'Reference', value: v.reference });
    if (SOURCE_NAME[v.sourceModule]) rows.push({ label: 'Where from', value: SOURCE_NAME[v.sourceModule] });
    rows.push({ label: 'Prepared by', value: v.preparedBy.startsWith('system:') ? 'Posted automatically' : who(v.preparedBy) });
    if (v.status === 'POSTED') rows.push({ label: 'Approved by', value: `${who(v.decidedBy)} on ${day(v.decidedAt)}` });
    if (v.status === 'REJECTED') rows.push({ label: 'Sent back by', value: `${who(v.decidedBy)}: ${v.decisionRemark}` });
    else if (v.decisionRemark) rows.push({ label: 'Remark', value: v.decisionRemark });
    return rows;
  });

  constructor() {
    effect(() => {
      const id = this.voucherId();
      const open = this.open();
      untracked(() => {
        if (open && id) this.load(id);
      });
    });
  }

  load(id: string = this.voucherId()): void {
    if (this.voucher()?.id !== id) {
      this.entries.set([]);
      this.entriesTotal.set(0);
      this.voucher.set(null);
      this.justPosted.set(false);
    }
    this.failed.set('');
    this.problem.set('');
    this.asking.set(null);
    this.fin.get<FinVoucher>(`/vouchers/${id}`).subscribe({
      next: (v) => this.voucher.set(v),
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  /** The module records behind an automatic voucher, a page at a time. */
  moreEntries(): void {
    const v = this.voucher()!;
    this.fin.get<{ items: FinSourceEntry[]; total: number }>(`/vouchers/${v.id}/sources`, { skip: this.entries().length, limit: 20 }).subscribe({
      next: (p) => {
        this.entries.update((all) => [...all, ...p.items]);
        this.entriesTotal.set(p.total);
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  historyText(action: string): string {
    return HISTORY[action] || action;
  }

  when(at: string): string {
    return day(at);
  }

  by = who;

  ask(what: Asking): void {
    this.reason = '';
    this.reversalDate = todayIso();
    this.problem.set('');
    this.asking.set(what);
  }

  private run(request: Observable<FinVoucher>, after?: (v: FinVoucher) => void): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (v) => {
        this.busy.set(false);
        this.asking.set(null);
        this.voucher.set(v);
        this.changed.emit();
        after?.(v);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  private path(action: string): string {
    return `/vouchers/${this.voucher()!.id}/${action}`;
  }

  approve(): void {
    this.confirming.set(false);
    this.run(this.fin.post<FinVoucher>(this.path('approve')), () => this.justPosted.set(true));
  }

  send(): void {
    this.run(this.fin.post<FinVoucher>(this.path('submit')));
  }

  recall(): void {
    this.run(this.fin.post<FinVoucher>(this.path('recall')));
  }

  discard(): void {
    this.run(this.fin.post<FinVoucher>(this.path('discard')));
  }

  confirmAsked(): void {
    if (this.reason.trim().length < 5) {
      this.problem.set('Give the reason (at least 5 letters).');
      return;
    }
    if (this.asking() === 'reject') {
      this.run(this.fin.post<FinVoucher>(this.path('reject'), { reason: this.reason.trim() }));
    } else {
      this.run(this.fin.post<FinVoucher>(this.path('reverse'), { reversalDate: this.reversalDate, reason: this.reason.trim() }),
        (reversal) => this.show.emit(reversal.id));
    }
  }
}
