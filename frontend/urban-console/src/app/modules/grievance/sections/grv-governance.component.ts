import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { GrvAccess, GrvGovernance, GrvLeagueRow } from '../../../core/models/grv.model';
import { Page } from '../../../core/models/ptx.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxRegister } from '../../property-tax/shared/ptx-register';
import { monthChoices, rowName } from '../insight-utils';
import { AnswersAsked, GrvAnswersComponent } from '../parts/grv-answers.component';
import { GrvPillarsComponent } from '../parts/grv-pillars.component';

const TABLES = [
  { by: 'ward', text: 'Wards', filter: 'wardId' }, { by: 'department', text: 'Departments', filter: 'departmentCode' }, { by: 'service', text: 'Services', filter: 'moduleCode' },
  { by: 'officer', text: 'Officers', filter: 'officer' }, { by: 'category', text: 'Kinds', filter: 'categoryCode' }, { by: 'channel', text: 'Channels', filter: 'channel' },
];

/** The good governance dashboard (SRS GRV-FR-029): six groups of indicators beside the month before, and the league tables. */
@Component({
  selector: 'app-grv-governance',
  standalone: true,
  imports: [...PJ_UI, GrvAnswersComponent, GrvPillarsComponent],
  template: `
    @let r = list;
    <div class="grv-dash-bar">
      <pj-field label="Month"><select class="pj-input" (change)="setMonth($any($event.target).value)">@for (m of months; track m.code) { <option [value]="m.code" [selected]="m.code === month()">{{ m.label }}</option> }</select></pj-field>
      @if (d(); as d) { <p class="ptx-muted">Changes are since {{ d.lastMonth }}.{{ d.running ? ' ' + d.label + ' is still running.' : '' }}</p> }
    </div>
    @if (failed()) { <pj-error-state heading="We could not load the indicators" (retry)="load()" /> }
    @else if (d(); as d) { <app-grv-pillars [pillars]="d.pillars" /> }
    @else { <div class="grv-pillars" aria-hidden="true">@for (n of [1, 2, 3, 4, 5, 6]; track n) { <div class="ptx-home-panel"><pj-skeleton width="50%" /><pj-skeleton width="90%" /><pj-skeleton width="80%" /></div> }</div> }

    <section class="ptx-section" aria-labelledby="grv-g-league">
      <div class="ptx-section-head"><h2 id="grv-g-league">League tables</h2><span class="ptx-muted">Best first</span></div>
      <div class="wtr-dash-switch grv-league-by" role="group" aria-label="Compare">@for (t of tables; track t.by) { <button type="button" [attr.aria-pressed]="by() === t.by" (click)="setBy(t.by)">{{ t.text }}</button> }</div>
      <div class="ptx-register">
        <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search the table" placeholder="Name" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
        @if (r.failed()) { <pj-error-state heading="We could not load the table" (retry)="r.load()" /> }
        @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">League table, {{ r.total() }} in all, the best first</caption>
              <thead><tr><th scope="col" class="pj-num">Place</th><th scope="col">Name</th><th scope="col" class="pj-num">Score</th><th scope="col" class="pj-num">Fixed</th><th scope="col" class="pj-num">Late now</th>
                <th scope="col" class="pj-num pj-col-md">In time</th><th scope="col" class="pj-num pj-col-md">Confirmed</th><th scope="col" class="pj-num pj-col-md">Not reopened</th><th scope="col" class="pj-num pj-col-lg">Checks passed</th><th scope="col" class="pj-num pj-col-lg">Net happy</th></tr></thead>
              @if (r.loading()) { <tbody pjSkeletonRows [rows]="8" [columns]="10" [hideFrom]="{ md: [5, 6, 7], lg: [8, 9] }"></tbody> }
              @else {
                <tbody>@for (x of r.rows(); track x.key) {
                  <tr class="pj-row"><td class="pj-num">{{ x.place ?? '–' }}</td>
                    <td><button type="button" class="pj-row-link" (click)="see(x)">{{ rowName(by(), x.key, x.name) }}</button>@if (x.note) { <span class="ptx-cell-note">{{ x.note }}</span> }</td>
                    <td class="pj-num"><b>{{ x.score?.toFixed(1) ?? 'Too few' }}</b></td><td class="pj-num">{{ x.fixed }}</td><td class="pj-num" [class.grv-late]="x.late">{{ x.late }}</td>
                    <td class="pj-num pj-col-md">{{ pc(x.inTime) }}</td><td class="pj-num pj-col-md">{{ pc(x.confirmed) }}</td><td class="pj-num pj-col-md">{{ pc(x.notReopened) }}</td><td class="pj-num pj-col-lg">{{ pc(x.audit) }}</td><td class="pj-num pj-col-lg">{{ x.net?.toFixed(1) ?? '–' }}</td></tr>
                }</tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-trophy-line" [heading]="r.search() ? 'Nothing matches' : 'No complaints this month'" /> }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="row" many="rows" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
        <p class="ptx-cell-note">The score is the average of what is known: fixed in time, confirmed by the citizen, not opened again, random checks passed, and how people felt. One with too few fixed in the month has no place.</p>
      </div>
    </section>
    <app-grv-answers [access]="access" [month]="month()" [asked]="asked()" (closed)="asked.set(null)" />`,
})
export class GrvGovernanceComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  readonly months = monthChoices();
  readonly tables = TABLES;
  readonly rowName = rowName;
  readonly month = signal(this.months[0].code);
  readonly by = signal('ward');
  readonly d = signal<GrvGovernance | null>(null);
  readonly failed = signal(false);
  readonly asked = signal<AnswersAsked | null>(null);
  readonly list = new PtxRegister<GrvLeagueRow>((q) => this.grv.get<Page<GrvLeagueRow>>('/governance/league', { ...q, by: this.by(), month: this.month() }), {}, {});

  ngOnInit(): void {
    this.load();
    this.list.load();
  }

  load(): void {
    const month = this.month();
    this.failed.set(false);
    this.grv.get<GrvGovernance>('/governance', { month }).subscribe({ next: (d) => { if (this.month() === month) this.d.set(d); }, error: () => this.failed.set(true) });
  }

  setMonth(code: string): void {
    this.month.set(code);
    this.load();
    this.list.reload();
  }

  setBy(by: string): void {
    this.by.set(by);
    this.list.search.set('');
    this.list.reload();
  }

  see(x: GrvLeagueRow): void {
    this.asked.set({ heading: `What people said: ${rowName(this.by(), x.key, x.name)}`, filters: { [TABLES.find((t) => t.by === this.by())!.filter]: x.key } });
  }

  pc(v: number | null): string {
    return v === null ? '–' : `${v.toFixed(1)}%`;
  }
}
