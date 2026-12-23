import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterDrive } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural, whenText } from '../../call-utils';
import { WaterDriveDoneComponent } from '../../dialogs/losses/water-drive-done.component';
import { WaterDriveFormComponent } from '../../dialogs/losses/water-drive-form.component';
import { WaterFaultFormComponent } from '../../dialogs/losses/water-fault-form.component';
import { monthName, percentText } from '../../network-utils';

/** Searches of one DMA at a time for leaks and illegal connections (SRS WTR-FR-023). */
@Component({
  selector: 'app-water-drives',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterDriveDoneComponent, WaterDriveFormComponent, WaterFaultFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Leak searches">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search the searches" placeholder="Number or DMA" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (can('losses.manage')) { <button type="button" class="pj-btn pj-btn-main" (click)="starting.set(true)"><app-icon name="ri-search-eye-line" [size]="18"></app-icon> Start a search</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="State"><select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)"><option value="">Any</option><option value="OPEN" [selected]="r.filters().status === 'OPEN'">Going on</option><option value="DONE" [selected]="r.filters().status === 'DONE'">Finished</option></select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the searches" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Leak searches, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">DMA</th><th scope="col" class="pj-col-md">Because of</th><th scope="col" class="pj-col-md">Crew</th><th scope="col" class="pj-num">Found</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="4" [columns]="5" [hideFrom]="{ md: [1, 2], lg: [] }"></tbody> } @else {
              <tbody>
                @for (d of r.rows(); track d.driveNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.driveNo === d.driveNo">
                    <td><button type="button" class="pj-row-link" (click)="r.open(d)">{{ d.area.name }}</button><span class="pj-cell-sub">{{ d.driveNo }}</span></td>
                    <td class="pj-col-md">{{ why(d) }}</td><td class="pj-col-md">{{ d.crewName || 'Not decided' }}</td>
                    <td class="pj-num">{{ d.leaks + d.illegal }}<span class="ptx-cell-note">{{ plural(d.leaks, 'leak') }}, {{ d.illegal }} illegal</span></td>
                    <td><pj-tag [tone]="d.status === 'DONE' ? 'done' : d.late ? 'problem' : 'pending'">{{ d.status === 'DONE' ? 'Finished' : d.late ? 'Late' : 'Going on' }}</pj-tag>@if (d.status === 'OPEN') { <span class="ptx-cell-note">by {{ dateText(d.dueOn) }}</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-search-eye-line" [heading]="r.narrowed() ? 'No searches match' : 'No searches yet'" text="Start one where the water balance shows a high loss." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="search" many="searches" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="'Search of ' + (r.panelRow()?.area?.name || '')" (closed)="r.closePanel()">
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        @if (can('losses.record') && r.panelRow()?.status === 'OPEN') {
          <button type="button" class="pj-btn pj-btn-main" (click)="act(logging)">Log a find</button><button type="button" class="pj-btn pj-btn-secondary" (click)="act(finishing)">Finish the search</button>
        }
      </div>
    </pj-side-panel>
    @if (starting()) { <app-water-drive-form (closed)="saved($event, 'has started')" /> }
    @if (finishing(); as d) { <app-water-drive-done [drive]="d" (closed)="saved($event, 'is finished')" /> }
    @if (logging(); as d) { <app-water-fault-form [access]="access" [drive]="d" (closed)="logged($event)" /> }
  `,
})
export class WaterDrivesComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly plural = plural;
  readonly dateText = dateText;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly starting = signal(false);
  readonly finishing = signal<WaterDrive | null>(null);
  readonly logging = signal<WaterDrive | null>(null);
  readonly list = new PtxRegister<WaterDrive, { status: string }>((q) => this.water.get<Page<WaterDrive>>('/losses/drives', q), { status: '' }, { status: (v) => (v === 'OPEN' ? 'Going on' : 'Finished') });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const d = this.list.panelRow();
    if (!d) return [];
    const rows: PjSummaryRow[] = [{ label: 'Number', value: d.driveNo, mono: true }, { label: 'Because of', value: this.why(d) }, { label: 'Crew', value: d.crewName || 'Not decided' }, { label: 'Done by', value: dateText(d.dueOn) }, { label: 'Found', value: `${plural(d.leaks, 'leak')}, ${plural(d.illegal, 'illegal connection')}` },
      { label: 'Started', value: `${whenText(d.startedAt)} by ${d.startedBy}` }];
    if (d.note) rows.push({ label: 'Look for', value: d.note });
    if (d.findings) rows.push({ label: 'Findings', value: d.findings });
    if (d.doneAt) rows.push({ label: 'Finished', value: `${whenText(d.doneAt)} by ${d.doneBy}` });
    return rows;
  });

  ngOnInit(): void {
    this.list.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  why(d: WaterDrive): string {
    return d.month && d.lossPercent != null ? `${percentText(d.lossPercent)} lost in ${monthName(d.month)}` : 'A planned search';
  }

  act(to: { set(d: WaterDrive | null): void }): void {
    this.list.closePanel();
    to.set(this.list.panelRow());
  }

  saved(d: WaterDrive | null, what: string): void {
    this.starting.set(false);
    this.finishing.set(null);
    if (!d) return;
    this.notice.set({ tone: 'ok', text: `The search of ${d.area.name} (${d.driveNo}) ${what}.` });
    this.list.load();
  }

  logged(f: { faultNo: string } | null): void {
    this.logging.set(null);
    if (!f) return;
    this.notice.set({ tone: 'ok', text: `${f.faultNo} is logged under this search.` });
    this.list.load();
  }
}
