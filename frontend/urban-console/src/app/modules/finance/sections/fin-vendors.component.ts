import { Component, OnInit, inject, input, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FinAccess, FinVendor } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinVendorFormComponent } from '../dialogs/vendor-form/fin-vendor-form.component';
import { FinVendorPanelComponent } from '../dialogs/vendor-panel/fin-vendor-panel.component';
import { vendorTag } from '../fin-utils';

/** The payee master (FIN-F03). */
@Component({
  selector: 'app-fin-vendors',
  standalone: true,
  imports: [IconComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent,
    TagComponent, PtxOutcomeComponent, FinVendorFormComponent, FinVendorPanelComponent],
  templateUrl: './fin-vendors.component.html',
})
export class FinVendorsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly formOpen = signal(false);
  readonly editing = signal<FinVendor | null>(null);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly statusOptions = [{ value: '', label: 'Any' }, { value: 'ACTIVE', label: 'Verified' }, { value: 'PENDING', label: 'To be verified' }, { value: 'BLOCKED', label: 'Blocked' }];
  readonly kindOptions = [
    { value: '', label: 'Any' }, { value: 'CONTRACTOR', label: 'Contractors' }, { value: 'SUPPLIER', label: 'Suppliers' }, { value: 'ADVOCATE', label: 'Advocates' },
    { value: 'UTILITY', label: 'Utilities' }, { value: 'EMPLOYEE', label: 'Employees' }, { value: 'OTHER', label: 'Others' },
  ];
  readonly list = new PjRegister<FinVendor, { status: string; kind: string }>((q) => this.fin.get<PjPage<FinVendor>>('/vendors', q), { status: '', kind: '' }, {
    status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
    kind: (v) => this.kindOptions.find((o) => o.value === v)?.label || v,
  });
  tagOf = vendorTag;

  ngOnInit(): void {
    this.list.limit.set(20);
    const status = this.route.snapshot.queryParamMap.get('status') || '';
    this.list.filters.update((f) => ({ ...f, status }));
    this.list.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  add(): void {
    this.editing.set(null);
    this.formOpen.set(true);
  }

  change(v: FinVendor): void {
    this.list.closePanel();
    this.editing.set(v);
    this.formOpen.set(true);
  }

  saved(v: FinVendor): void {
    this.formOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `${v.name} is saved and waits for someone else to verify it.` });
    this.list.reload();
  }
}
