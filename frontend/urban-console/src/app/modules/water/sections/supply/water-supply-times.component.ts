import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { SupplyTimes } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural, whenText } from '../../call-utils';
import { WaterTimesFormComponent } from '../../dialogs/supply/water-times-form.component';
import { rowText } from '../../network-utils';

/** When water comes, area by area (SRS WTR-FR-025). */
@Component({
  selector: 'app-water-supply-times',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterTimesFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (without() && !r.filters().missing) {
      <div class="wtr-hint"><p><b>{{ plural(without(), 'DMA has', 'DMAs have') }} no supply times.</b> People there cannot see when water comes.</p><button type="button" class="pj-btn pj-btn-secondary" (click)="r.setFilter('missing', 'true')">Show them</button></div>
    }
    <section class="ptx-register" aria-label="Supply times">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search areas" placeholder="Zone or DMA" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" [showFilters]="false" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="editing.set({ start: null })"><app-icon name="ri-time-line" [size]="18"></app-icon> Publish times</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the supply times" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Supply times, {{ r.total() }} areas</caption>
            <thead><tr><th scope="col">Area</th><th scope="col">Water comes</th><th scope="col" class="pj-col-md">Next</th><th scope="col" class="pj-col-lg">Published</th>@if (canManage) { <th scope="col"><span class="pj-sr-only">Change</span></th> }</tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="canManage ? 5 : 4" [hideFrom]="{ md: [2], lg: [3] }"></tbody> } @else {
              <tbody>
                @for (t of r.rows(); track t.area.id) {
                  <tr>
                    <td><b>{{ t.area.name }}</b><span class="ptx-cell-note">{{ t.area.kind === 'ZONE' ? 'Pressure zone' : t.pressureZone ? 'DMA in ' + t.pressureZone.name : 'DMA' }}</span></td>
                    <td>
                      @for (x of t.rows; track $index) { <span class="wtr-time-line">{{ rowText(x) }}</span> } @empty { <span [class.wtr-late]="t.area.kind === 'DMA'">Not published</span> }
                      @if (t.fromZone) { <span class="ptx-cell-note">The zone’s times</span> }
                      @if (t.note) { <span class="ptx-cell-note">{{ t.note }}</span> }
                      @if (t.coming; as c) { <span class="ptx-cell-note"><b>From {{ dateText(c.fromDate) }}:</b> {{ c.text }}</span> }
                    </td>
                    <td class="pj-col-md">@if (t.next; as n) { @if (n.now) { <pj-tag tone="done">Coming now</pj-tag><span class="ptx-cell-note">until {{ whenText(n.endsAt) }}</span> } @else { {{ whenText(n.startsAt) }} } } @else { – }</td>
                    <td class="pj-col-lg">@if (t.publishedAt && !t.fromZone) { {{ dateText(t.publishedAt) }}<span class="ptx-cell-note">by {{ t.publishedBy }}@if (t.told) {, {{ plural(t.told, 'person', 'people') }} told }</span> } @else { – }</td>
                    @if (canManage) { <td><button type="button" class="pj-btn pj-btn-tertiary" (click)="editing.set({ start: t })" [attr.aria-label]="'Change the times of ' + t.area.name">Change</button></td> }
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-time-line" [heading]="r.narrowed() ? 'Nothing matches' : 'No areas yet'" text="Add the zones and DMAs first, then publish when each gets water." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="area" many="areas" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    @if (editing(); as e) { <app-water-times-form [start]="e.start" (closed)="saved($event)" /> }
  `,
})
export class WaterSupplyTimesComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly plural = plural;
  readonly dateText = dateText;
  readonly whenText = whenText;
  readonly rowText = rowText;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly without = signal(0);
  readonly editing = signal<{ start: SupplyTimes | null } | null>(null);
  readonly list = new PtxRegister<SupplyTimes, { missing: string }>((q) => this.water.get<Page<SupplyTimes>>('/supply/times', q), { missing: '' }, { missing: () => 'Without supply times' });

  ngOnInit(): void {
    this.refresh();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('supply.manage');
  }

  refresh(): void {
    this.list.load();
    this.water.get<{ withoutTimes: number }>('/supply/times', { limit: 1 }).subscribe({ next: (p) => this.without.set(p.withoutTimes || 0), error: () => this.without.set(0) });
  }

  saved(done: { message: string; areas: number; told: number } | null): void {
    this.editing.set(null);
    if (!done) return;
    this.notice.set({ tone: 'ok', text: `The times are published for ${plural(done.areas, 'area')}. ${done.told ? `${plural(done.told, 'person is', 'people are')} told by SMS.` : 'No SMS was sent.'}` });
    this.refresh();
  }
}
