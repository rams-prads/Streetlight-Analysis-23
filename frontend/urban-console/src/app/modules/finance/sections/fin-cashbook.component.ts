import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { moneyExact, moneyShort } from '../../../shared/format/pj-format';
import { tap } from 'rxjs/operators';
import { FinAccess, FinBalance, FinCashAccount } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonComponent,
} from '../../../shared/ui';
import { HEAD_KIND, balanceText } from '../fin-utils';
import { FinLedgerComponent } from './fin-ledger.component';

type CashPage = PjPage<FinCashAccount> & { asOf: string; totalHeld: FinBalance };

/**
 * Cash and bank book: what is held today and how it splits between cash, cheques, online collections and banks; then the
 * accounts in two groups, each with its share and balance, largest first. An account opens its book.
 */
@Component({
  selector: 'app-fin-cashbook',
  standalone: true,
  imports: [IconComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, EmptyStateComponent, ErrorStateComponent, FinLedgerComponent],
  templateUrl: './fin-cashbook.component.html',
})
export class FinCashbookComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);

  readonly held = signal<FinBalance | null>(null);
  readonly chosen = signal<FinCashAccount | null>(null);
  readonly list = new PjRegister<FinCashAccount>(
    (q) => this.fin.get<CashPage>('/books/cash-accounts', q).pipe(tap((p) => this.held.set(p.totalHeld))),
    {},
  );

  balance = balanceText;
  kind = HEAD_KIND;
  short = moneyShort;
  exact = moneyExact;

  /** A balance as money held: debit is held, credit (an overdraft) is owed. */
  signed(b: FinBalance): number {
    return b.side === 'Cr' ? -b.amount : b.amount;
  }

  share(a: FinCashAccount): number {
    const all = this.held(), mine = this.signed(a.balance);
    const total = all ? this.signed(all) : 0;
    return total > 0 && mine > 0 ? Math.min(100, (mine / total) * 100) : 0;
  }

  pct(a: FinCashAccount): string {
    const s = this.share(a);
    return s > 0 && s < 1 ? 'under 1%' : `${Math.round(s)}%`;
  }

  /** Cash, cheques and online money first (it is on its way to a bank), then the bank accounts; each largest first. */
  readonly groups = computed(() => {
    const rows = this.list.rows(), bank = rows.filter((a) => a.kind === 'BANK'), other = rows.filter((a) => a.kind !== 'BANK');
    const by = (xs: FinCashAccount[]) => [...xs].sort((x, y) => this.signed(y.balance) - this.signed(x.balance) || x.code.localeCompare(y.code));
    const sum = (xs: FinCashAccount[]) => xs.reduce((s, a) => s + this.signed(a.balance), 0);
    return [
      { key: 'other', title: 'Cash and money in transit', rows: by(other), total: sum(other) },
      { key: 'bank', title: 'Bank accounts', rows: by(bank), total: sum(bank) },
    ].filter((g) => g.rows.length);
  });

  /** How the money held splits by kind; only when every account is on the page, so the parts add up to the whole. */
  readonly kinds = computed(() => {
    const rows = this.list.rows(), all = this.held();
    if (!all || this.list.narrowed() || rows.length < this.list.total()) return null;
    const total = this.signed(all);
    const order = ['CASH', 'CHEQUES', 'GATEWAY', 'BANK'];
    return order.filter((k) => rows.some((a) => a.kind === k)).map((k) => {
      const mine = rows.filter((a) => a.kind === k), amount = mine.reduce((s, a) => s + this.signed(a.balance), 0);
      return { key: k, label: ({ BANK: 'At banks', GATEWAY: 'Online collections', CHEQUES: 'Cheques in hand', CASH: 'Cash in hand' } as Record<string, string>)[k] ?? this.kind[k], amount, count: mine.length, share: total > 0 ? Math.max(amount, 0) / total : 0 };
    });
  });

  splitLabel(): string {
    return (this.kinds() ?? []).map((k) => `${k.label} ${Math.round(k.share * 100)}%`).join(', ');
  }

  ngOnInit(): void {
    this.list.limit.set(50);
    this.list.load();
  }

  back(): void {
    this.chosen.set(null);
    this.list.load();
  }
}
