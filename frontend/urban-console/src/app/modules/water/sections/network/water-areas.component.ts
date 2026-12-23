import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterArea } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { plural, wardsText } from '../../call-utils';
import { WaterAreaFormComponent } from '../../dialogs/network/water-area-form.component';

/** The pressure zones and metered areas (DMAs) every connection sits in (SRS WTR-FR-001). */
@Component({
  selector: 'app-water-areas',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterAreaFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (unplaced()) { <div class="wtr-hint"><p><b>{{ plural(unplaced(), 'connection is', 'connections are') }} in no DMA.</b> Draw the outlines, or add their wards to a DMA, so their water is counted.</p></div> }
    <section class="ptx-register" aria-label="Zones and DMAs">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search zones and DMAs" placeholder="Name or code" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="edit(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a zone or DMA</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="Kind"><select class="pj-input" (change)="r.setFilter('kind', $any($event.target).value)">@for (o of kinds; track o.value) { <option [value]="o.value" [selected]="r.filters().kind === o.value">{{ o.label }}</option> }</select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the zones" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Zones and DMAs, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Name</th><th scope="col" class="pj-col-md">Kind</th><th scope="col" class="pj-col-lg">Wards</th><th scope="col" class="pj-num">Connections</th><th scope="col" class="pj-num pj-col-md">With a meter</th><th scope="col" class="pj-num pj-col-lg">Bulk meters</th><th scope="col">Outline</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="7" [hideFrom]="{ md: [1, 4], lg: [2, 5] }"></tbody> } @else {
              <tbody>
                @for (a of r.rows(); track a.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === a.id">
                    <td><button type="button" class="pj-row-link" (click)="r.open(a)">{{ a.name }}</button><span class="pj-cell-sub">{{ a.code }}</span></td>
                    <td class="pj-col-md">{{ a.kind === 'DMA' ? 'DMA' : 'Pressure zone' }}<span class="ptx-cell-note">{{ a.kind === 'DMA' ? (a.parent ? 'in ' + a.parent.name : 'In no zone') : plural(a.dmas, 'DMA') }}</span></td>
                    <td class="pj-col-lg">{{ wards(a) }}</td>
                    <td class="pj-num">{{ a.connections }}</td>
                    <td class="pj-num pj-col-md">{{ a.connections ? share(a) + '%' : '–' }}</td>
                    <td class="pj-num pj-col-lg">@if (a.bulkMeters) { {{ a.bulkMeters }} } @else { <span [class.wtr-late]="a.kind === 'DMA'">None</span> }</td>
                    <td><pj-tag [tone]="!a.isActive ? 'neutral' : a.hasOutline && !a.isApproximate ? 'done' : 'pending'">{{ !a.isActive ? 'Not in use' : !a.hasOutline ? 'Not drawn' : a.isApproximate ? 'Approximate' : 'Surveyed' }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-shape-line" [heading]="r.narrowed() ? 'Nothing matches' : 'No zones or DMAs yet'" text="Add each metered area. Water lost, supply times and shutdowns are all kept by DMA." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="area" many="areas" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.name || ''" (closed)="r.closePanel()">
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">@if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="edit(r.panelRow())">Change it</button> }</div>
    </pj-side-panel>
    @if (editing(); as e) { <app-water-area-form [access]="access" [area]="e.area" (closed)="saved($event)" /> }
  `,
})
export class WaterAreasComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly plural = plural;
  readonly kinds = [{ value: '', label: 'Both' }, { value: 'DMA', label: 'DMAs' }, { value: 'ZONE', label: 'Pressure zones' }];
  readonly notice = signal<PtxOutcome | null>(null);
  readonly unplaced = signal(0);
  readonly editing = signal<{ area: WaterArea | null } | null>(null);
  readonly list = new PtxRegister<WaterArea, { kind: string }>((q) => this.water.get<Page<WaterArea> & { unplaced: number }>('/network/areas', q), { kind: '' }, { kind: (v) => this.kinds.find((k) => k.value === v)?.label || v });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const a = this.list.panelRow();
    if (!a) return [];
    return [
      { label: 'Kind', value: a.kind === 'DMA' ? 'DMA (metered area)' : 'Pressure zone' }, ...(a.kind === 'DMA' ? [{ label: 'Pressure zone', value: a.parent?.name || 'None' }] : [{ label: 'DMAs in it', value: String(a.dmas) }]),
      { label: 'Wards', value: a.wards.map((w) => `${w.wardNumber} ${w.wardName}`).join(', ') || 'None' }, { label: 'Connections', value: `${a.connections}, of which ${a.metered} have a meter` },
      { label: 'Bulk meters measuring into it', value: a.bulkMeters ? String(a.bulkMeters) : 'None: water lost cannot be worked out' },
    ];
  });

  ngOnInit(): void {
    this.refresh();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('network.manage');
  }

  wards(a: WaterArea): string {
    return a.wards.length === 1 ? `Ward ${a.wards[0].wardNumber} · ${a.wards[0].wardName}` : wardsText(a.wards.map((w) => w.wardNumber));
  }

  share(a: WaterArea): number {
    return Math.round((a.metered / a.connections) * 100);
  }

  refresh(): void {
    this.list.load();
    this.water.get<{ unplaced: number }>('/network/areas', { limit: 1 }).subscribe({ next: (p) => this.unplaced.set(p.unplaced || 0), error: () => this.unplaced.set(0) });
  }

  edit(area: WaterArea | null): void {
    this.list.closePanel();
    this.editing.set({ area });
  }

  saved(a: (WaterArea & { moved: number }) | null): void {
    this.editing.set(null);
    if (!a) return;
    this.notice.set({ tone: 'ok', text: `${a.name} is saved.${a.moved ? ` ${plural(a.moved, 'connection')} moved to a different area.` : ''}` });
    this.refresh();
  }
}
