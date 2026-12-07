import { Component, OnInit, inject, input, signal } from '@angular/core';
import { DecimalPipe } from '@angular/common';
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

/** Cash and bank book: what is held in all, then a card for each cash, cheque, bank and online account with its share; a card
 * opens that account's book. */
@Component({
  selector: 'app-fin-cashbook',
  standalone: true,
  imports: [IconComponent, DecimalPipe, FilterBarComponent, PaginationComponent, SkeletonComponent, EmptyStateComponent, ErrorStateComponent, FinLedgerComponent],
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

  icon(kind: string): string {
    return { CASH: 'ri-money-rupee-circle-line', CHEQUES: 'ri-file-paper-2-line', BANK: 'ri-bank-line', GATEWAY: 'ri-global-line' }[kind] ?? 'ri-wallet-3-line';
  }

  ngOnInit(): void {
    this.list.limit.set(20);
    this.list.load();
  }

  back(): void {
    this.chosen.set(null);
    this.list.load();
  }
}
