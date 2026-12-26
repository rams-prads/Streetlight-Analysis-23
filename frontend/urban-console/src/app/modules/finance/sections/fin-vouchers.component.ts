import { Component, DestroyRef, OnInit, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { FinAccess, FinCodeName, FinVoucherRow } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { FinVoucherFormComponent } from '../dialogs/voucher-form/fin-voucher-form.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { VOUCHER_TYPE, day, todayIso, voucherTag, who } from '../fin-utils';
import { tap } from 'rxjs/operators';

type VoucherPage = PjPage<FinVoucherRow> & { counts?: Record<string, number> };

/**
 * Voucher register, and the approvals queue (the same list of vouchers waiting for a second person). A row opens the voucher in
 * the side panel; "New voucher" and "Change it" open the form in place of the list.
 */
@Component({
  selector: 'app-fin-vouchers',
  standalone: true,
  imports: [PjMoneyPipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, PaginationComponent, FinVoucherFormComponent, FinVoucherPanelComponent],
  templateUrl: './fin-vouchers.component.html',
})
export class FinVouchersComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly view = input('');
  readonly approvals = input(false);

  private fin = inject(FinService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private destroyRef = inject(DestroyRef);

  readonly funds = signal<FinCodeName[]>([]);
  readonly editId = signal('');
  /** How many vouchers each status holds under the current search and filters, for the tabs. */
  readonly counts = signal<Record<string, number>>({});
  readonly tabs = [
    { value: '', label: 'All', key: 'ALL' }, { value: 'DRAFT', label: 'Drafts', key: 'DRAFT' },
    { value: 'SUBMITTED', label: 'Waiting for approval', key: 'SUBMITTED' }, { value: 'REJECTED', label: 'Sent back', key: 'REJECTED' },
    { value: 'POSTED', label: 'Posted', key: 'POSTED' },
  ];

  readonly statusOptions = [
    { value: '', label: 'Any' }, { value: 'DRAFT', label: 'Draft' }, { value: 'SUBMITTED', label: 'Waiting for approval' },
    { value: 'POSTED', label: 'Posted' }, { value: 'REJECTED', label: 'Sent back' }, { value: 'DISCARDED', label: 'Discarded' },
  ];
  readonly typeOptions = Object.entries(VOUCHER_TYPE).map(([value, label]) => ({ value, label }));
  readonly sourceOptions = [
    { value: 'MANUAL', label: 'Typed in' }, { value: 'PTX', label: 'From Property Tax' }, { value: 'WTR', label: 'From Water' }, { value: 'TRL', label: 'From Trade Licences' }, { value: 'UCH', label: 'From User Charges' }, { value: 'TPL', label: 'From Town Planning' }, { value: 'BPM', label: 'From Building Permissions' }, { value: 'FNC', label: 'From Fire NOC' },
    { value: 'BANK', label: 'Bank settlements and statement lines' }, { value: 'DEPOSIT', label: 'Refundable deposits' },
    { value: 'BILL', label: 'Passed bills' }, { value: 'PAYMENT', label: 'Payment orders' }, { value: 'ADVANCE', label: 'Advance money returned' },
    { value: 'ACCRUAL', label: 'Accruals and provisions' }, { value: 'CLOSING', label: 'Year-end close' },
    { value: 'GRANT', label: 'Grants' }, { value: 'PAYROLL', label: 'Payroll' }, { value: 'ASSET', label: 'Fixed assets' },
    { value: 'TREASURY', label: 'Loans and investments' }, { value: 'STOCK', label: 'Stores' }, { value: 'GST', label: 'GST' }, { value: 'BOND', label: 'Municipal bonds' }, { value: 'STAFF', label: 'Pension and leave' },
  ];

  readonly list = new PjRegister<FinVoucherRow, { status: string; type: string; fundId: string; source: string; from: string; to: string }>(
    (q) => this.fin.get<VoucherPage>('/vouchers', { ...q, ...(this.approvals() ? { status: 'SUBMITTED' } : {}) })
      .pipe(tap((p: VoucherPage) => this.counts.set(p.counts ?? {}))),
    { status: '', type: '', fundId: '', source: '', from: '', to: '' },
    {
      status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
      type: (v) => this.typeOptions.find((o) => o.value === v)?.label || v,
      fundId: (v) => this.funds().find((f) => f.id === v)?.name || 'One fund',
      source: (v) => this.sourceOptions.find((o) => o.value === v)?.label || v,
      from: (v) => `From ${v}`,
      to: (v) => `To ${v}`,
    },
  );

  tag = voucherTag;

  /** A day heading above the first voucher of each date: "Today", "Yesterday" or the date. */
  dayLabel(iso: string): string {
    const today = todayIso(), y = new Date(Date.parse(today) - 86_400_000).toISOString().slice(0, 10);
    return iso === today ? 'Today' : iso === y ? 'Yesterday' : day(iso);
  }

  newDay(i: number): boolean {
    const rows = this.list.rows();
    return i === 0 || rows[i - 1].voucherDate !== rows[i].voucherDate;
  }
  typeName = VOUCHER_TYPE;
  by = who;

  ngOnInit(): void {
    if (this.view() === 'new') {
      this.editId.set(this.route.snapshot.queryParamMap.get('edit') || '');
      return;
    }
    this.fin.funds().subscribe({ next: (f) => this.funds.set(f), error: () => this.funds.set([]) });
    this.list.limit.set(20);
    let first = true;
    // ?status= narrows the list (links from the home page) and ?id= opens a voucher (links and the top bar's search)
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((p) => {
      const status = p.get('status') || '';
      const id = p.get('id');
      if (first || status !== this.list.filters().status) {
        first = false;
        this.list.filters.update((f) => ({ ...f, status }));
        this.list.reload();
      }
      if (id) this.openId(id);
    });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  openId(id: string): void {
    this.list.open({ id } as FinVoucherRow);
  }

  edit(id: string): void {
    this.list.closePanel();
    this.router.navigate(['/modules/fin', 'vouchers', 'new'], { queryParams: { edit: id } });
  }

  leaveForm(id: string): void {
    this.router.navigate(['/modules/fin', 'vouchers'], { queryParams: id ? { id } : {} });
  }

  closePanel(): void {
    this.list.closePanel();
    if (this.route.snapshot.queryParamMap.has('id')) {
      this.router.navigate([], { relativeTo: this.route, queryParams: { id: null }, queryParamsHandling: 'merge', replaceUrl: true });
    }
  }
}
