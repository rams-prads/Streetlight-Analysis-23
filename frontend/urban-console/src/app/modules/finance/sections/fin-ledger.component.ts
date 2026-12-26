import { Component, DestroyRef, OnInit, computed, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';
import { of } from 'rxjs';
import { tap } from 'rxjs/operators';
import { FinAccess, FinCodeName, FinHead, FinLedgerRow, FinLedgerSummary } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { FinOffice } from '../offices/fin-offices';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import { FinBalanceLineComponent } from '../books/fin-balance-line.component';
import { HEAD_KIND, HEAD_TYPE } from '../fin-utils';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
} from '../../../shared/ui';
import { FinHeadPickerComponent } from '../dialogs/head-picker/fin-head-picker.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { balanceText, errorText, paise, saveBlob, todayIso } from '../fin-utils';

type LedgerPage = PjPage<FinLedgerRow> & { summary: FinLedgerSummary };

/**
 * The ledger of one account: the sum (opening, in, out, closing) written out, the balance as a line over the period, then every
 * posted entry with the running balance, to the paisa. Also used inside the cash and bank book, where the account is already
 * chosen.
 */
@Component({
  selector: 'app-fin-ledger',
  standalone: true,
  imports: [IconComponent, PjDatePipe, FilterBarComponent, FieldComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, FinHeadPickerComponent, FinVoucherPanelComponent, FinBalanceLineComponent],
  templateUrl: './fin-ledger.component.html',
})
export class FinLedgerComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  /** Set by the cash and bank book: the account is fixed and the picker is hidden. */
  readonly fixed = input<{ id: string; code: string; name: string } | null>(null);

  private fin = inject(FinService);
  private dialog = inject(DialogService);
  private route = inject(ActivatedRoute);
  private destroyRef = inject(DestroyRef);

  readonly head = signal<FinHead | null>(null);
  readonly headId = signal('');
  readonly funds = signal<FinCodeName[]>([]);
  readonly offices = signal<FinOffice[]>([]);
  readonly summary = signal<FinLedgerSummary | null>(null);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);
  readonly today = todayIso();

  readonly list = new PjRegister<FinLedgerRow, { fundId: string; officeId: string; from: string; to: string }>(
    (q) => {
      if (!this.headId()) return of({ items: [], total: 0, skip: 0, limit: 20 });
      this.loadLine(q);
      return this.fin.get<LedgerPage>('/books/ledger', { ...q, headId: this.headId() }).pipe(tap((p) => this.summary.set(p.summary)));
    },
    { fundId: '', officeId: '', from: '', to: '' },
    { fundId: (v) => this.funds().find((f) => f.id === v)?.name || 'One fund', officeId: (v) => this.offices().find((o) => o.id === v)?.name || 'One office', from: (v) => `From ${v}`, to: (v) => `To ${v}` },
  );

  paise = paise;
  balance = balanceText;
  exact = moneyExact;
  readonly line = signal<[string, number][]>([]);
  private lineKey = '';

  /** Every account, cash and bank included, speaks of debits and credits. */
  readonly words = computed(() => ({ dr: 'Debits', cr: 'Credits' }));
  /** The sum in the account's own direction: what adds to it first, then what takes from it. */
  readonly sumParts = computed(() => {
    const s = this.summary(), w = this.words();
    if (!s) return null;
    return this.creditNatured()
      ? { addsLabel: w.cr, adds: s.credit, takesLabel: w.dr, takes: s.debit }
      : { addsLabel: w.dr, adds: s.debit, takesLabel: w.cr, takes: s.credit };
  });
  /** Income and liabilities are read as credit balances, everything else as debit balances. */
  readonly creditNatured = computed(() => ['INCOME', 'LIABILITY'].includes(this.summary()?.head.headType ?? ''));
  readonly headWords = computed(() => {
    const h = this.summary()?.head;
    return h ? [HEAD_TYPE[h.headType], h.kind ? HEAD_KIND[h.kind] : ''].filter(Boolean).join(' · ') : '';
  });

  signedBalance(b: { amount: number; side: string }): string {
    const own = !b.amount || (this.creditNatured() ? b.side === 'Cr' : b.side === 'Dr');
    return `${own ? '' : '− '}${moneyExact(b.amount)}`;
  }

  private loadLine(q: { [key: string]: any }): void {
    const params = { headId: this.headId(), from: q['from'] || '', to: q['to'] || '', fundId: q['fundId'] || '', officeId: q['officeId'] || '' };
    const key = JSON.stringify(params);
    if (key === this.lineKey) return;
    this.lineKey = key;
    this.line.set([]);
    this.fin.get<{ points: [string, number][]; headType: string }>('/books/ledger/line', params).subscribe({
      next: (r) => this.line.set(r.points.map(([d, v]) => [d, ['INCOME', 'LIABILITY'].includes(r.headType) ? -v : v])),
      error: () => this.line.set([]),
    });
  }

  ngOnInit(): void {
    this.list.limit.set(20);
    this.fin.funds().subscribe({ next: (f) => this.funds.set(f), error: () => this.funds.set([]) });
    this.fin.officesInUse().subscribe({ next: (o) => this.offices.set(o), error: () => this.offices.set([]) });
    const fixed = this.fixed();
    if (fixed) {
      this.show(fixed.id);
      return;
    }
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((p) => {
      const id = p.get('headId');
      if (id && id !== this.headId()) {
        // opened from a list of one fund or office: the ledger keeps to it, so the two figures match
        this.list.filters.update((f) => ({ ...f, fundId: p.get('fundId') || '', officeId: p.get('officeId') || '' }));
        this.show(id);
      }
    });
    if (!this.headId()) this.list.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  pick(h: FinHead | null): void {
    this.head.set(h);
    this.show(h?.id || '');
  }

  private show(id: string): void {
    this.headId.set(id);
    this.summary.set(null);
    this.list.reload();
  }

  /** The picker's text when the account came from a link: filled in from the ledger's own answer. */
  pickerHead(): FinHead | null {
    const chosen = this.head();
    if (chosen) return chosen;
    const s = this.summary();
    return s ? ({ ...s.head, parentCode: null, isPosting: true, isActive: true } as FinHead) : null;
  }

  openVoucher(id: string): void {
    if (!this.can('voucher.view')) return;
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }

  download(): void {
    this.fin.download('/books/ledger/export', { headId: this.headId(), ...this.list.filters() }).subscribe({
      next: (b) => saveBlob(b, `ledger-${this.summary()?.head.code || 'account'}-${this.today}.csv`),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
