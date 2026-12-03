import { Component, OnInit, inject, input, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { FinAccess, FinBalance, FinCashAccount } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
} from '../../../shared/ui';
import { HEAD_KIND, balanceText } from '../fin-utils';
import { FinLedgerComponent } from './fin-ledger.component';

type CashPage = PjPage<FinCashAccount> & { asOf: string; totalHeld: FinBalance };

/** Cash and bank book: what each cash, cheque, bank and online account holds; choosing one reads its ledger. */
@Component({
  selector: 'app-fin-cashbook',
  standalone: true,
  imports: [IconComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent, FinLedgerComponent],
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

  ngOnInit(): void {
    this.list.limit.set(20);
    this.list.load();
  }

  back(): void {
    this.chosen.set(null);
    this.list.load();
  }
}
