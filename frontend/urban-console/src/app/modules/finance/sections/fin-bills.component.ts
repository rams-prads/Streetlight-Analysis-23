import { Component, DestroyRef, OnInit, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { FinAccess, FinBillRow } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { FinBillFormComponent } from '../dialogs/bill-form/fin-bill-form.component';
import { FinBillPanelComponent } from '../dialogs/bill-panel/fin-bill-panel.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { billTag, who } from '../fin-utils';

/** Bills (FIN-F11): from entry through pre-audit to payment. */
@Component({
  selector: 'app-fin-bills',
  standalone: true,
  imports: [PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, FinBillFormComponent, FinBillPanelComponent, FinVoucherPanelComponent],
  templateUrl: './fin-bills.component.html',
})
export class FinBillsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly view = input('');
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private destroyRef = inject(DestroyRef);

  readonly editId = signal('');
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);
  readonly statusOptions = [
    { value: '', label: 'All but cancelled' }, { value: 'SUBMITTED', label: 'Waiting to be passed' }, { value: 'RETURNED', label: 'Sent back' },
    { value: 'DRAFT', label: 'Drafts' }, { value: 'TO_PAY', label: 'Passed, to be paid' }, { value: 'PASSED', label: 'Passed' }, { value: 'CANCELLED', label: 'Cancelled' },
  ];
  readonly typeOptions = [
    { value: '', label: 'Any' }, { value: 'WORKS', label: 'Works' }, { value: 'SUPPLY', label: 'Supply' }, { value: 'LEGAL', label: 'Legal' },
    { value: 'ENERGY', label: 'Energy' }, { value: 'SCHEME', label: 'Scheme' }, { value: 'IMPREST', label: 'Imprest' }, { value: 'OTHER', label: 'Other' },
  ];
  readonly list = new PjRegister<FinBillRow, { status: string; type: string }>((q) => this.fin.get<PjPage<FinBillRow>>('/bills', q), { status: '', type: '' }, {
    status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
    type: (v) => this.typeOptions.find((o) => o.value === v)?.label || v,
  });
  tagOf = billTag;
  by = who;

  ngOnInit(): void {
    if (this.view() === 'new') {
      this.editId.set(this.route.snapshot.queryParamMap.get('edit') || '');
      return;
    }
    this.list.limit.set(20);
    let first = true;
    // ?status= narrows the list (links from the home page) and ?id= opens a bill (after saving one)
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((p) => {
      const status = p.get('status') || '';
      const id = p.get('id');
      if (first || status !== this.list.filters().status) {
        first = false;
        this.list.filters.update((f) => ({ ...f, status }));
        this.list.reload();
      }
      if (id) this.list.open({ id } as FinBillRow);
    });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  edit(id: string): void {
    this.list.closePanel();
    this.router.navigate(['/modules/fin', 'bills', 'new'], { queryParams: { edit: id } });
  }

  leaveForm(id: string): void {
    this.router.navigate(['/modules/fin', 'bills'], { queryParams: id ? { id } : {} });
  }

  closePanel(): void {
    this.list.closePanel();
    if (this.route.snapshot.queryParamMap.has('id')) {
      this.router.navigate([], { relativeTo: this.route, queryParams: { id: null }, queryParamsHandling: 'merge', replaceUrl: true });
    }
  }

  openVoucher(id: string): void {
    this.closePanel();
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
