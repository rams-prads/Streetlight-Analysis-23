import { Component, OnInit, inject, input, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FinAccess, FinAdvance } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinAdvanceFormComponent } from '../dialogs/advance-form/fin-advance-form.component';
import { FinAdvancePanelComponent } from '../dialogs/advance-panel/fin-advance-panel.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { advanceTag } from '../fin-utils';

/** Advances and imprest (FIN-F14). */
@Component({
  selector: 'app-fin-advances',
  standalone: true,
  imports: [IconComponent, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinAdvanceFormComponent, FinAdvancePanelComponent, FinVoucherPanelComponent],
  templateUrl: './fin-advances.component.html',
})
export class FinAdvancesComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly formOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);
  readonly statusOptions = [{ value: '', label: 'Any' }, { value: 'REQUESTED', label: 'Waiting for approval' }, { value: 'APPROVED', label: 'Approved' }, { value: 'REJECTED', label: 'Refused' }];
  readonly kindOptions = [{ value: '', label: 'Any' }, { value: 'MOBILISATION', label: 'Mobilisation' }, { value: 'SUPPLIER', label: 'Supplier' }, { value: 'STAFF', label: 'Staff' }, { value: 'IMPREST', label: 'Imprest' }];
  readonly list = new PjRegister<FinAdvance, { status: string; kind: string }>((q) => this.fin.get<PjPage<FinAdvance>>('/advances', q), { status: '', kind: '' }, {
    status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
    kind: (v) => this.kindOptions.find((o) => o.value === v)?.label || v,
  });
  tagOf = advanceTag;

  ngOnInit(): void {
    this.list.limit.set(20);
    const status = this.route.snapshot.queryParamMap.get('status') || '';
    this.list.filters.update((f) => ({ ...f, status }));
    this.list.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  saved(a: FinAdvance): void {
    this.formOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `Advance ${a.number} is waiting for someone else to approve it.` });
    this.list.reload();
  }

  openVoucher(id: string): void {
    this.list.closePanel();
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
