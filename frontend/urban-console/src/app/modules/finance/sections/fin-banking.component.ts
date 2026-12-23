import { Component, OnInit, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { tap } from 'rxjs/operators';
import { FinAccess, FinBankDeposit, FinClose, FinModuleCode, FinOnlineReceipt } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { FinBankDepositFormComponent } from '../dialogs/bank-deposit-form/fin-bank-deposit-form.component';
import { FinDepositConfirmComponent, depositTag } from '../dialogs/deposit-confirm/fin-deposit-confirm.component';
import { FinSettlementFormComponent } from '../dialogs/settlement-form/fin-settlement-form.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { todayIso, who } from '../fin-utils';
import { FinTabsComponent } from './fin-tabs.component';

/** Bank deposits (FIN-F08, F10): counted closings to take to the bank, deposits waiting to be confirmed, and online money. */
@Component({
  selector: 'app-fin-banking',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, FinTabsComponent, FinBankDepositFormComponent, FinDepositConfirmComponent, FinSettlementFormComponent,
    FinVoucherPanelComponent],
  templateUrl: './fin-banking.component.html',
})
export class FinBankingComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly module = signal('PTX');
  readonly tab = signal('closes');
  readonly moduleTabs = [{ id: 'PTX', label: 'Property Tax' }, { id: 'WTR', label: 'Water' }, { id: 'TRL', label: 'Trade Licences' }, { id: 'UCH', label: 'User Charges' }];
  readonly tabs = [{ id: 'closes', label: 'To take to the bank' }, { id: 'deposits', label: 'Deposits' }, { id: 'online', label: 'Online money' }];
  readonly today = todayIso();

  readonly picked = signal<Map<string, FinClose>>(new Map());
  readonly pickedList = computed(() => [...this.picked().values()]);
  readonly pickedTotal = computed(() => this.pickedList().reduce((s, c) => s + Math.round((c.cash + c.cheques) * 100), 0) / 100);
  readonly notCounted = signal(0);
  readonly prepareOpen = signal(false);

  readonly upto = signal(todayIso());
  readonly onlineTotal = signal(0);
  readonly settleOpen = signal(false);

  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);

  readonly closes = new PjRegister<FinClose>((q) => this.fin.get<PjPage<FinClose> & { notYetCounted: number }>('/banking/closes', { ...q, module: this.module() })
    .pipe(tap((p) => this.notCounted.set(p.notYetCounted))), {});
  readonly deposits = new PjRegister<FinBankDeposit>((q) => this.fin.get<PjPage<FinBankDeposit>>('/banking/deposits', { ...q, module: this.module() }), {});
  readonly online = new PjRegister<FinOnlineReceipt>((q) => this.fin.get<PjPage<FinOnlineReceipt> & { totalAmount: number }>('/banking/online',
    { ...q, module: this.module(), upto: this.upto() }).pipe(tap((p) => this.onlineTotal.set(p.totalAmount))), {});

  tagOf = depositTag;
  money = moneyExact;
  by = who;

  constructor() {
    effect(() => {
      this.module();
      const tab = this.tab();
      this.upto();
      untracked(() => {
        this.picked.set(new Map());
        if (tab === 'closes') this.closes.reload();
        if (tab === 'deposits') this.deposits.reload();
        if (tab === 'online') this.online.reload();
      });
    });
  }

  ngOnInit(): void {
    for (const r of [this.closes, this.deposits, this.online]) r.limit.set(10);
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab) this.tab.set(tab);
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  moduleCode(): FinModuleCode {
    return this.module() as FinModuleCode;
  }

  toggle(c: FinClose): void {
    this.picked.update((m) => {
      const next = new Map(m);
      if (next.has(c.id)) next.delete(c.id);
      else next.set(c.id, c);
      return next;
    });
  }

  deposited(): void {
    this.closes.load();
  }

  closePrepare(): void {
    this.prepareOpen.set(false);
    this.picked.set(new Map());
  }

  openVoucher(id: string): void {
    this.deposits.closePanel();
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
