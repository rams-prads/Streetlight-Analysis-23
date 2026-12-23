import { Component, OnInit, effect, inject, input, signal, untracked } from '@angular/core';
import { tap } from 'rxjs/operators';
import { FinAccess, FinDeposit, FinBookingDeposit, FinWaterDeposit } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinDepositNewComponent } from '../dialogs/deposit-new/fin-deposit-new.component';
import { FinDepositPanelComponent, heldTag } from '../dialogs/deposit-panel/fin-deposit-panel.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { FinTabsComponent } from './fin-tabs.component';

/** Refundable deposits (FIN-F09): earnest money and security held by Finance, and Water's connection deposits. */
@Component({
  selector: 'app-fin-deposits',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinTabsComponent, FinDepositNewComponent, FinDepositPanelComponent, FinVoucherPanelComponent],
  templateUrl: './fin-deposits.component.html',
})
export class FinDepositsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);

  readonly tab = signal('held');
  readonly tabs = [{ id: 'held', label: 'Held by Finance' }, { id: 'water', label: 'Water connection deposits' }, { id: 'bookings', label: 'Bookings and road permits' }];
  readonly newOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly waterTotal = signal(0);
  readonly bookingTotal = signal(0);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);
  readonly statusOptions = [{ value: '', label: 'Any' }, { value: 'HELD', label: 'Held' }, { value: 'AWAITING', label: 'Waiting for approval' }, { value: 'CLOSED', label: 'Released' }];

  readonly list = new PjRegister<FinDeposit, { status: string }>((q) => this.fin.get<PjPage<FinDeposit>>('/deposits', q), { status: '' }, {
    status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
  });
  readonly water = new PjRegister<FinWaterDeposit>((q) => this.fin.get<PjPage<FinWaterDeposit> & { totalHeld: number }>('/deposits/water', q)
    .pipe(tap((p) => this.waterTotal.set(p.totalHeld))), {});

  readonly bookings = new PjRegister<FinBookingDeposit>((q) => this.fin.get<PjPage<FinBookingDeposit> & { totalHeld: number }>('/deposits/bookings', q)
    .pipe(tap((p) => this.bookingTotal.set(Number(p.totalHeld)))), {});

  tagOf = heldTag;
  money = moneyExact;

  constructor() {
    effect(() => {
      const tab = this.tab();
      untracked(() => (tab === 'held' ? this.list : tab === 'water' ? this.water : this.bookings).load());
    });
  }

  ngOnInit(): void {
    this.list.limit.set(20);
    this.water.limit.set(20);
    this.bookings.limit.set(20);
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  saved(d: FinDeposit): void {
    this.newOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `Deposit ${d.depositNo} is sent for approval as voucher ${d.receiptVoucherNo}.` });
    this.list.reload();
  }

  openVoucher(id: string): void {
    this.list.closePanel();
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
