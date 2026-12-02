import { Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';
import { PropertySummary, PtxAccess } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PJ_PAGE_SIZES, PaginationComponent, PjFilterChip,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PropertyDetailDialogComponent } from './dialogs/property-detail-dialog/property-detail-dialog.component';
import { PropertyPanelComponent, propertyTag } from './dialogs/property-panel/property-panel.component';
import { errorText, saveBlob, todayIso } from '../ptx-utils';

interface Filters {
  wardId: string;
  paymentStatus: string;
  status: string;
  locationPending: string;
}

const NO_FILTERS: Filters = { wardId: '', paymentStatus: '', status: '', locationPending: '' };

/**
 * Property register (PT-04, PT-05; PUROJAS spec 7.2): search by property number, old number, owner, mobile or door number,
 * filters as removable chips, paging, and a record panel that opens from the right when a row is chosen.
 */
@Component({
  selector: 'app-ptx-properties',
  standalone: true,
  imports: [
    IconComponent, PjMoneyPipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, PaginationComponent, PropertyPanelComponent, PropertyDetailDialogComponent,
  ],
  templateUrl: './ptx-properties.component.html',
})
export class PtxPropertiesComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private route = inject(ActivatedRoute);
  private destroyRef = inject(DestroyRef);
  i18n = inject(PtxI18nService);

  readonly search = signal('');
  readonly filters = signal<Filters>({ ...NO_FILTERS });
  readonly filtersOpen = signal(false);
  readonly rows = signal<PropertySummary[]>([]);
  readonly total = signal(0);
  readonly skip = signal(0);
  readonly limit = signal<number>(PJ_PAGE_SIZES[2]);
  readonly loading = signal(true);
  readonly failed = signal(false);
  readonly loadedAt = signal<Date | null>(null);

  /** The record panel's property; kept after it closes so the panel does not empty while it slides away. */
  readonly panelRow = signal<PropertySummary | null>(null);
  readonly panelOpen = signal(false);
  /** The full record, opened from the panel (or straight away when the property is not in the list). */
  readonly openUpin = signal<string | null>(null);
  /** A property number asked for in the address (?upin=), opened once the list has loaded. */
  private wanted: string | null = null;
  private request = 0;

  readonly paymentOptions = [
    { value: '', label: 'Any' },
    { value: 'PAID', label: 'Paid' },
    { value: 'DUE', label: 'Due this half-year only' },
    { value: 'ARREARS', label: 'Older dues (arrears)' },
  ];
  readonly statusOptions = [
    { value: '', label: 'Any' },
    { value: 'ACTIVE', label: 'Active' },
    { value: 'RETIRED', label: 'Closed (split or merged)' },
  ];

  /** The filters that are on, as removable chips. */
  readonly chips = computed<PjFilterChip[]>(() => {
    const f = this.filters();
    const list: PjFilterChip[] = [];
    if (f.wardId) {
      const w = this.access.wards.find((x) => x.wardId === f.wardId);
      list.push({ id: 'wardId', label: w ? `${this.i18n.t('ward')} ${w.wardNumber} · ${w.wardName}` : this.i18n.t('ward') });
    }
    if (f.paymentStatus) list.push({ id: 'paymentStatus', label: this.paymentOptions.find((o) => o.value === f.paymentStatus)?.label || f.paymentStatus });
    if (f.status) list.push({ id: 'status', label: this.statusOptions.find((o) => o.value === f.status)?.label || f.status });
    if (f.locationPending) list.push({ id: 'locationPending', label: 'Map location still to capture' });
    return list;
  });

  ngOnInit(): void {
    // ?upin= opens that property: on arrival, and again when the top bar's search picks another one while this page is open
    let shown: string | null | undefined;
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((q) => {
      const upin = q.get('upin');
      if (shown !== undefined && upin === shown) return;
      const first = shown === undefined;
      shown = upin;
      if (upin) {
        this.search.set(upin);
        this.skip.set(0);
        this.wanted = upin;
      }
      if (first || upin) this.load();
    });
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  tag = propertyTag;

  /** The short notes under an address: vacant land, a map location still to capture. */
  notes(p: PropertySummary): string {
    return [p.propertyType === 'VACANT_LAND' ? 'Vacant land' : '', p.locationPending ? 'Map location still to capture' : ''].filter((x) => x).join(' · ');
  }

  setFilter(key: keyof Filters, value: string): void {
    this.filters.update((f) => ({ ...f, [key]: value }));
    this.applyFilters();
  }

  removeFilter(key: string): void {
    this.setFilter(key as keyof Filters, '');
  }

  clearFilters(): void {
    this.filters.set({ ...NO_FILTERS });
    this.applyFilters();
  }

  clearAll(): void {
    this.search.set('');
    this.clearFilters();
  }

  applyFilters(): void {
    this.skip.set(0);
    this.load();
  }

  load(): void {
    const id = ++this.request;
    this.loading.set(true);
    this.failed.set(false);
    const f = this.filters();
    this.ptx.properties({ search: this.search(), ...f, skip: this.skip(), limit: this.limit() }).subscribe({
      next: (r) => {
        if (id !== this.request) return;
        this.rows.set(r.items);
        this.total.set(r.total);
        this.loading.set(false);
        this.loadedAt.set(new Date());
        this.openWanted();
      },
      error: () => {
        if (id !== this.request) return;
        this.rows.set([]);
        this.total.set(0);
        this.loading.set(false);
        this.failed.set(true);
      },
    });
  }

  /** A property asked for by number opens in the panel; one not in the list (a closed number, say) opens as the full record. */
  private openWanted(): void {
    const upin = this.wanted;
    if (!upin) return;
    this.wanted = null;
    const row = this.rows().find((p) => p.upin === upin);
    if (row) this.openPanel(row);
    else this.openUpin.set(upin);
  }

  openPanel(p: PropertySummary): void {
    this.panelRow.set(p);
    this.panelOpen.set(true);
  }

  openRecord(upin: string): void {
    this.panelOpen.set(false);
    this.openUpin.set(upin);
  }

  exportRegister(): void {
    this.ptx.getBlob('/export/register?format=csv').subscribe({
      next: (b) => saveBlob(b, `property-register-${todayIso()}.csv`),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  onClosed(changed: boolean): void {
    this.openUpin.set(null);
    if (changed) this.load();
  }
}
