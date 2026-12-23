import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterShutdown } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { plural, wardsText, whenText } from '../../call-utils';
import { WaterShutdownChangeComponent } from '../../dialogs/supply/water-shutdown-change.component';
import { WaterShutdownFormComponent } from '../../dialogs/supply/water-shutdown-form.component';
import { shutdownTag } from '../../network-utils';

/** Planned shutdowns, with everyone in the areas told beforehand (SRS WTR-FR-025). */
@Component({
  selector: 'app-water-shutdowns',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterShutdownChangeComponent, WaterShutdownFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Planned shutdowns">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search shutdowns" placeholder="Number, reason or area" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="planning.set(true)"><app-icon name="ri-pause-circle-line" [size]="18"></app-icon> Plan a shutdown</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="State"><select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">@for (o of states; track o.value) { <option [value]="o.value" [selected]="r.filters().status === o.value">{{ o.label }}</option> }</select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the shutdowns" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Shutdowns, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Why</th><th scope="col">When</th><th scope="col" class="pj-col-md">Where</th><th scope="col" class="pj-num pj-col-lg">People told</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="5" [columns]="5" [hideFrom]="{ md: [2], lg: [3] }"></tbody> } @else {
              <tbody>
                @for (s of r.rows(); track s.shutdownNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.shutdownNo === s.shutdownNo">
                    <td><button type="button" class="pj-row-link" (click)="r.open(s)">{{ s.reason }}</button><span class="pj-cell-sub">{{ s.shutdownNo }}</span></td>
                    <td>{{ whenText(s.startsAt) }}<span class="ptx-cell-note">to {{ whenText(s.endsAt) }}</span></td>
                    <td class="pj-col-md">{{ names(s) }}<span class="ptx-cell-note">{{ wardsText(numbers(s)) }}</span></td>
                    <td class="pj-num pj-col-lg">{{ s.told }}</td>
                    <td><pj-tag [tone]="tag(s).tone">{{ tag(s).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-pause-circle-line" [heading]="r.narrowed() ? 'No shutdowns match' : 'No shutdowns planned'" text="Plan one before work on a main starts, and everyone in the area is told by SMS." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="shutdown" many="shutdowns" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.reason || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as s) { <pj-tag pjPanelTag [tone]="tag(s).tone">{{ tag(s).text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        @if (canManage && r.panelRow()?.status === 'PLANNED') {
          @if (r.panelRow()?.state === 'COMING') { <button type="button" class="pj-btn pj-btn-main" (click)="change('MOVE')">Change the time</button><button type="button" class="pj-btn pj-btn-danger" (click)="change('CANCEL')">Call it off</button> }
          @else { <button type="button" class="pj-btn pj-btn-main" (click)="change('OVER')">The water is back</button><button type="button" class="pj-btn pj-btn-secondary" (click)="change('MOVE')">It takes longer</button> }
        }
      </div>
    </pj-side-panel>
    @if (planning()) { <app-water-shutdown-form [noticeHours]="noticeHours()" (closed)="saved($event, 'is planned')" /> }
    @if (changing(); as c) { <app-water-shutdown-change [shutdown]="c.s" [action]="c.action" (closed)="saved($event, 'is changed')" /> }
  `,
})
export class WaterShutdownsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly whenText = whenText;
  readonly wardsText = wardsText;
  readonly tag = shutdownTag;
  readonly states = [{ value: '', label: 'Any' }, { value: 'PLANNED', label: 'Planned or going on' }, { value: 'OVER', label: 'Over' }, { value: 'CANCELLED', label: 'Called off' }];
  readonly notice = signal<PtxOutcome | null>(null);
  readonly noticeHours = signal(24);
  readonly planning = signal(false);
  readonly changing = signal<{ s: WaterShutdown; action: 'MOVE' | 'CANCEL' | 'OVER' } | null>(null);
  readonly list = new PtxRegister<WaterShutdown, { status: string }>((q) => this.water.get<Page<WaterShutdown> & { noticeHours: number }>('/supply/shutdowns', q).pipe(tap((p) => p.noticeHours && this.noticeHours.set(p.noticeHours))),
    { status: '' }, { status: (v) => this.states.find((s) => s.value === v)?.label || v });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const s = this.list.panelRow();
    if (!s) return [];
    const rows: PjSummaryRow[] = [{ label: 'Number', value: s.shutdownNo, mono: true }, { label: 'From', value: whenText(s.startsAt) }, { label: 'To', value: whenText(s.endsAt) }, { label: 'Areas', value: this.names(s) },
      { label: 'Wards', value: s.wards.map((w) => `${w.wardNumber} ${w.wardName}`).join(', ') || '–' }, { label: 'People told', value: String(s.told) }, { label: 'Planned by', value: `${s.createdBy}, ${whenText(s.createdAt)}` }];
    if (s.shortNotice) rows.push({ label: 'Why at short notice', value: s.shortNotice });
    for (const c of s.changes || []) rows.push({ label: ({ MOVE: 'Time changed', CANCEL: 'Called off', OVER: 'Water back' } as Record<string, string>)[c.action] || 'Changed', value: `${c.note} (${whenText(c.at)})` });
    return rows;
  });

  ngOnInit(): void {
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('supply.manage');
  }

  names(s: WaterShutdown): string {
    return s.areas.map((a) => a.name).join(', ');
  }

  numbers(s: WaterShutdown): number[] {
    return s.wards.map((w) => w.wardNumber);
  }

  change(action: 'MOVE' | 'CANCEL' | 'OVER'): void {
    this.list.closePanel();
    this.changing.set({ s: this.list.panelRow()!, action });
  }

  saved(s: WaterShutdown | null, what: string): void {
    this.planning.set(false);
    this.changing.set(null);
    if (!s) return;
    this.notice.set({ tone: 'ok', text: `${s.shutdownNo} ${s.status === 'CANCELLED' ? 'is called off' : s.status === 'OVER' ? 'is over' : what}. ${plural(s.told, 'person is', 'people are')} told by SMS.` });
    this.list.load();
  }
}
