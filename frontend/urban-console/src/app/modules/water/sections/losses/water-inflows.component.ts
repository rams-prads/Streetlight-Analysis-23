import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { BulkMeterMonth } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural } from '../../call-utils';
import { WaterInflowFormComponent } from '../../dialogs/losses/water-inflow-form.component';
import { everyRow, klText, monthName, pastMonths } from '../../network-utils';

/** Water put into each area, day by day, from bulk meters or SCADA (SRS WTR-FR-022). */
@Component({
  selector: 'app-water-inflows',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterInflowFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Bulk meter readings">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search bulk meters" placeholder="Meter name or number" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        <select class="pj-input short" aria-label="Month" (change)="r.setFilter('month', $any($event.target).value)">@for (m of months; track m.value) { <option [value]="m.value" [selected]="m.value === r.filters().month">{{ m.label }}</option> }</select>
        @if (canRecord) { <button type="button" class="pj-btn pj-btn-main" (click)="enter()" [disabled]="opening()"><app-icon name="ri-edit-line" [size]="18"></app-icon> Enter readings</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the readings" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Bulk meters in {{ monthName(r.filters().month) }}, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Bulk meter</th><th scope="col" class="pj-col-md">Measures into</th><th scope="col" class="pj-num">Water in the month</th><th scope="col">Days read</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="5" [columns]="4" [hideFrom]="{ md: [1], lg: [] }"></tbody> } @else {
              <tbody>
                @for (m of r.rows(); track m.assetNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.assetNo === m.assetNo">
                    <td><button type="button" class="pj-row-link" (click)="r.open(m)">{{ m.name }}</button><span class="pj-cell-sub">{{ m.assetNo }}</span>@if (m.status !== 'WORKING') { <pj-tag tone="problem">Not working</pj-tag> }</td>
                    <td class="pj-col-md">{{ m.intoArea?.name || '–' }}@if (m.fromArea) { <span class="ptx-cell-note">from {{ m.fromArea.name }}</span> }</td>
                    <td class="pj-num">{{ klText(m.totalKl) }}</td>
                    <td>{{ m.daysRead }}@if (m.daysMissing) { <span class="ptx-cell-note wtr-late">{{ plural(m.daysMissing, 'day') }} missing</span> } @else { <span class="ptx-cell-note">none missing</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-dashboard-3-line" [heading]="r.narrowed() ? 'No bulk meters match' : 'No bulk meters yet'" text="Add the bulk meters under Pipes and equipment. Each measures the water going into a zone or DMA." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="bulk meter" many="bulk meters" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.name || ''" (closed)="r.closePanel()">
      <p class="ptx-muted">{{ monthName(r.filters().month) }}, {{ klText(r.panelRow()?.totalKl) }}</p>
      <ul class="wtr-lines">@for (d of days(); track d.day) { <li><span>{{ dateText(d.day) }}</span><b>{{ klText(d.kl) }}</b><span class="ptx-muted">{{ d.source === 'SCADA' ? 'SCADA' : d.by }}</span></li> } @empty { <li><span>No readings this month.</span></li> }</ul>
    </pj-side-panel>
    @if (entering(); as m) { <app-water-inflow-form [meters]="m" (closed)="saved($event)" /> }
  `,
})
export class WaterInflowsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly klText = klText;
  readonly monthName = monthName;
  readonly dateText = dateText;
  readonly plural = plural;
  readonly months = pastMonths(12, true);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly entering = signal<BulkMeterMonth[] | null>(null);
  readonly opening = signal(false);
  readonly list = new PtxRegister<BulkMeterMonth, { month: string }>((q) => this.water.get<Page<BulkMeterMonth>>('/losses/inflows', q), { month: this.months[0].value }, {});
  readonly days = computed(() => [...(this.list.panelRow()?.days || [])].sort((a, b) => b.day.localeCompare(a.day)));

  ngOnInit(): void {
    this.list.load();
  }

  get canRecord(): boolean {
    return this.access.permissions.includes('losses.record');
  }

  /** The form lists every bulk meter, not just the page on screen. */
  enter(): void {
    this.opening.set(true);
    everyRow<BulkMeterMonth>(this.water, '/losses/inflows', { month: this.months[0].value }).pipe(tap(() => this.opening.set(false))).subscribe({
      next: (m) => (m.length ? this.entering.set(m) : this.notice.set({ tone: 'error', text: 'Add the bulk meters under Pipes and equipment first.' })),
      error: () => { this.opening.set(false); this.notice.set({ tone: 'error', text: 'The bulk meters could not be loaded. Try again.' }); },
    });
  }

  saved(r: { saved: number; corrected: number } | null): void {
    this.entering.set(null);
    if (!r) return;
    this.notice.set({ tone: 'ok', text: `${plural(r.saved, 'reading')} saved${r.corrected ? `, ${r.corrected} corrected` : ''}.` });
    this.list.load();
  }
}
