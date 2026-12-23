import { Component, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FinAccess, FinControl, FinModuleCode, FinPostingModule, FinPostingRun, FinPostingSetup, FinSourceEntry, FinVoucherRow } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { plural } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonComponent, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { MODULE_NAME, balanceText, day, errorText, paise, voucherTag, who } from '../fin-utils';
import { FinTabsComponent } from './fin-tabs.component';

/**
 * Module postings (FIN-F07): whether Property Tax, Water and Trade Licences money is flowing, "Post now", the check of books against modules,
 * the vouchers made, and the entries waiting in suspense.
 */
@Component({
  selector: 'app-fin-postings',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, TagComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PtxOutcomeComponent, FinTabsComponent, FinVoucherPanelComponent],
  templateUrl: './fin-postings.component.html',
})
export class FinPostingsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly navigate = output<string>();

  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly setup = signal<FinPostingSetup | null>(null);
  readonly control = signal<FinControl | null>(null);
  readonly failed = signal(false);
  readonly busy = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly tab = signal('check');
  readonly module = signal('PTX');
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);

  readonly tabs = computed(() => [
    { id: 'check', label: 'Books against modules' },
    { id: 'vouchers', label: 'Vouchers posted' },
    { id: 'suspense', label: 'In suspense', count: this.setup()?.suspenseEntries },
  ]);
  readonly moduleTabs = [{ id: 'PTX', label: 'Property Tax' }, { id: 'WTR', label: 'Water' }, { id: 'TRL', label: 'Trade Licences' }, { id: 'UCH', label: 'User Charges' }];

  readonly vouchers = new PjRegister<FinVoucherRow>((q) => this.fin.get<PjPage<FinVoucherRow>>('/vouchers', { ...q, source: this.module() }), {});
  readonly suspense = new PjRegister<FinSourceEntry>((q) => this.fin.get<PjPage<FinSourceEntry>>('/postings/exceptions', q), {});

  money = paise;
  balance = balanceText;
  date = day;
  by = who;
  tag = voucherTag;
  names = MODULE_NAME;

  constructor() {
    effect(() => {
      const tab = this.tab();
      this.module();
      untracked(() => {
        if (tab === 'vouchers') this.vouchers.reload();
        if (tab === 'suspense') this.suspense.reload();
      });
    });
  }

  ngOnInit(): void {
    this.vouchers.limit.set(10);
    this.suspense.limit.set(10);
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab) this.tab.set(tab);
    this.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  load(): void {
    this.failed.set(false);
    this.fin.get<FinPostingSetup>('/postings/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.failed.set(true) });
    this.fin.get<FinControl>('/postings/control').subscribe({ next: (c) => this.control.set(c), error: () => this.failed.set(true) });
  }

  private refresh(): void {
    this.load();
    if (this.tab() === 'vouchers') this.vouchers.load();
    if (this.tab() === 'suspense') this.suspense.load();
  }

  waiting(): number {
    return this.setup()?.modules.filter((m) => m.linked).reduce((n, m) => n + m.waiting, 0) || 0;
  }

  post(): void {
    this.busy.set(true);
    this.outcome.set(null);
    this.fin.post<FinPostingRun>('/postings/run').subscribe({
      next: (r) => {
        this.busy.set(false);
        const parts = [r.entries ? `${plural(r.entries, 'record')} posted into ${plural(r.vouchers, 'voucher')}.` : 'Nothing was waiting to be posted.'];
        if (r.suspenseEntries) parts.push(`${plural(r.suspenseEntries, 'record went', 'records went')} to suspense.`);
        parts.push(...r.problems);
        this.outcome.set({ tone: r.problems.length || r.suspenseEntries ? 'warn' : 'ok', text: parts.join(' ') });
        this.refresh();
      },
      error: (e) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'error', text: errorText(e) });
      },
    });
  }

  clearSuspense(): void {
    this.busy.set(true);
    this.fin.post<{ cleared: number; vouchers: string[] }>('/postings/exceptions/clear').subscribe({
      next: (r) => {
        this.busy.set(false);
        this.outcome.set(r.cleared
          ? { tone: 'ok', text: `${plural(r.cleared, 'record')} moved out of suspense by ${r.vouchers.join(', ')}.` }
          : { tone: 'warn', text: 'Nothing could be moved yet: give the missing cases an account under Posting setup first.' });
        this.refresh();
      },
      error: (e) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'error', text: errorText(e) });
      },
    });
  }

  switchLink(m: FinPostingModule): void {
    this.fin.post(`/postings/modules/${m.code}/link`, { enabled: !m.linked }).subscribe({
      next: () => {
        this.outcome.set({ tone: 'ok', text: m.linked ? `${m.name} money no longer posts into the books.` : `${m.name} money now posts into the books.` });
        this.load();
      },
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }

  openVoucher(id: string): void {
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }

  moduleName(code: FinModuleCode): string {
    return MODULE_NAME[code];
  }
}
