import { Component, OnInit, inject, signal } from '@angular/core';
import { GrvCommitteeReport } from '../../../core/models/grv.model';
import { Page } from '../../../core/models/ptx.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText } from '../grv-utils';
import { GrvCommitteeReportComponent } from '../parts/grv-committee-report.component';

/** The monthly good governance reports for the Standing Committee (SRS GRV-FR-029), one made each time a month ends. */
@Component({
  selector: 'app-grv-committee',
  standalone: true,
  imports: [...PJ_UI, GrvCommitteeReportComponent],
  template: `
    @let r = list;
    @if (opened()) { <app-grv-committee-report [month]="opened()" (back)="opened.set('')" (placed)="r.load()" /> }
    @else {
      <section class="ptx-register" aria-label="Standing Committee reports">
        <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search reports" placeholder="Month or resolution number" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
        @if (r.filtersOpen()) {
          <div class="ptx-filter-panel" role="group" aria-label="Filters"><pj-field label="Show"><select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">
            @for (o of views; track o.code) { <option [value]="o.code" [selected]="r.filters()['status'] === o.code">{{ o.text }}</option> }</select></pj-field>
            <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div></div>
        }
        @if (r.failed()) { <pj-error-state heading="We could not load the reports" (retry)="r.load()" /> }
        @else {
          <div class="pj-table-wrap"><table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Standing Committee reports, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Month</th><th scope="col" class="pj-num">Happiness index</th><th scope="col" class="pj-col-md">Made</th><th scope="col">Committee</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="4" [hideFrom]="{ md: [2], lg: [] }"></tbody> }
            @else { <tbody>@for (x of r.rows(); track x.month) {
              <tr class="pj-row"><td><button type="button" class="pj-row-link" (click)="opened.set(x.month)">{{ x.label }}</button></td><td class="pj-num">{{ x.score?.toFixed(1) ?? 'No answers' }}</td><td class="pj-col-md">{{ dayText(x.madeAt) }}</td>
                <td>@if (x.placedOn) { <pj-tag tone="done">Placed</pj-tag><span class="ptx-cell-note">{{ dayText(x.placedOn) }}{{ x.resolutionNo ? ', ' + x.resolutionNo : '' }}</span> } @else { <pj-tag tone="pending">To be placed</pj-tag> }</td></tr> }</tbody> }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-file-chart-line" [heading]="r.narrowed() ? 'No reports match' : 'No reports yet'" text="A report is made each time a month ends." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="report" many="reports" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /></div>
        }
      </section>
    }`,
})
export class GrvCommitteeComponent implements OnInit {
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly opened = signal('');
  readonly views = [{ code: '', text: 'Every report' }, { code: 'waiting', text: 'To be placed' }, { code: 'placed', text: 'Placed' }];
  readonly list = new PtxRegister<GrvCommitteeReport>((q) => this.grv.get<Page<GrvCommitteeReport>>('/governance/reports', q), { status: '' }, { status: (v) => this.views.find((o) => o.code === v)?.text || v });

  ngOnInit(): void {
    this.list.load();
  }
}
