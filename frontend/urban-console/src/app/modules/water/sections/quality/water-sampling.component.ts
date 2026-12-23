import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { SamplingPoint, WaterSample } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { MiniMapComponent, PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural, whenText } from '../../call-utils';
import { WaterSampleFormComponent } from '../../dialogs/quality/water-sample-form.component';
import { sampleTag, wardOf } from '../../network-utils';

/** Where water is sampled, what the last sample said, and which point is due (SRS WTR-FR-024). */
@Component({
  selector: 'app-water-sampling',
  standalone: true,
  imports: [...PJ_UI, MiniMapComponent, PtxOutcomeComponent, WaterSampleFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Sampling points">
      <div class="wtr-kinds" role="group" aria-label="Which points">
        <button type="button" [attr.aria-pressed]="!r.filters().due" (click)="r.setFilter('due', '')">All points</button>
        <button type="button" [attr.aria-pressed]="!!r.filters().due" (click)="r.setFilter('due', 'true')">Due now <b>{{ dueCount() }}</b></button>
      </div>
      <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search sampling points" placeholder="Name or number" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
      @if (r.failed()) { <pj-error-state heading="We could not load the sampling points" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Sampling points, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Sampling point</th><th scope="col" class="pj-col-md">DMA and ward</th><th scope="col">Last sample</th><th scope="col">Next</th>@if (canSample) { <th scope="col"><span class="pj-sr-only">Take a sample</span></th> }</tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="5" [columns]="canSample ? 5 : 4" [hideFrom]="{ md: [1], lg: [] }"></tbody> } @else {
              <tbody>
                @for (p of r.rows(); track p.pointNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.pointNo === p.pointNo">
                    <td><button type="button" class="pj-row-link" (click)="open(p)">{{ p.name }}</button><span class="pj-cell-sub">{{ p.pointNo }}</span></td>
                    <td class="pj-col-md">{{ p.dma?.name || 'In no DMA' }}<span class="ptx-cell-note">{{ wardOf(p) }}</span></td>
                    <td>@if (p.last; as l) { <pj-tag [tone]="tag(l.status).tone">{{ tag(l.status).text }}</pj-tag><span class="ptx-cell-note">{{ whenText(l.takenAt) }}</span> } @else { Never sampled }</td>
                    <td>@if (p.due) { <span class="wtr-late">Due now</span> } @else if (p.last?.status === 'AT_LAB') { Waiting for results } @else { {{ dateText(p.nextOn) }} }<span class="ptx-cell-note">every {{ plural(p.everyDays, 'day') }}</span></td>
                    @if (canSample) { <td><button type="button" class="pj-btn pj-btn-secondary" (click)="taking.set(p)" [attr.aria-label]="'Take a sample at ' + p.name">Take a sample</button></td> }
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-test-tube-line" [heading]="r.narrowed() ? 'Nothing matches' : 'No sampling points yet'" text="Add them under Pipes and equipment: a tap in each DMA where the water is tested." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="sampling point" many="sampling points" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.name || ''" (closed)="r.closePanel()">
      <pj-summary-list [rows]="facts()" />
      @if (r.panelOpen() && r.panelRow(); as p) { <pj-mini-map [lat]="p.latitude" [lng]="p.longitude" [label]="'Map of ' + p.name" /> }
      @if (history().length) {
        <h3 class="wtr-block-title">Samples taken here</h3>
        <ul class="wtr-lines">@for (s of history(); track s.sampleNo) { <li><span>{{ whenText(s.takenAt) }}<span class="ptx-cell-note">{{ s.failed.join(', ') }}</span></span><pj-tag [tone]="tag(s.status).tone">{{ tag(s.status).text }}</pj-tag></li> }</ul>
      }
    </pj-side-panel>
    @if (taking(); as p) { <app-water-sample-form [point]="p" (closed)="saved($event)" /> }
  `,
})
export class WaterSamplingComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly plural = plural;
  readonly dateText = dateText;
  readonly whenText = whenText;
  readonly wardOf = wardOf;
  readonly tag = sampleTag;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly dueCount = signal(0);
  readonly taking = signal<SamplingPoint | null>(null);
  readonly history = signal<WaterSample[]>([]);
  readonly list = new PtxRegister<SamplingPoint, { due: string }>((q) => this.water.get<Page<SamplingPoint> & { dueCount: number }>('/quality/points', q).pipe(tap((p) => this.dueCount.set(p.dueCount || 0))), { due: '' }, {});
  readonly facts = computed<PjSummaryRow[]>(() => {
    const p = this.list.panelRow();
    return p ? [{ label: 'Number', value: p.pointNo, mono: true }, { label: 'DMA', value: p.dma?.name || 'None' }, { label: 'Ward', value: wardOf(p) }, { label: 'Sampled every', value: plural(p.everyDays, 'day') }, { label: 'Next sample', value: p.due ? 'Due now' : dateText(p.nextOn) }] : [];
  });

  ngOnInit(): void {
    this.list.load();
  }

  get canSample(): boolean {
    return this.access.permissions.includes('quality.sample');
  }

  open(p: SamplingPoint): void {
    this.list.open(p);
    this.history.set([]);
    this.water.get<Page<WaterSample>>('/quality/samples', { pointNo: p.pointNo, limit: 10 }).subscribe({ next: (x) => this.list.panelRow()?.pointNo === p.pointNo && this.history.set(x.items), error: () => undefined });
  }

  saved(s: WaterSample | null): void {
    this.taking.set(null);
    if (!s) return;
    this.notice.set({ tone: 'ok', text: `Sample ${s.sampleNo} from ${s.pointName} is saved. Write this number on the bottle. Its results are entered under Samples and results.` });
    this.list.load();
  }
}
