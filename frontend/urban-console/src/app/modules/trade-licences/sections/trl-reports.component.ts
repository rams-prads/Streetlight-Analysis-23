import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TrlAccess, TrlCityReport, TrlRoadGap, TrlRoadReport, TrlTradeReport, TrlWardReport } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyShort, moneyWhole } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FigureComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonComponent,
  SkeletonRowsComponent,
} from '../../../shared/ui';
import { saveBlob } from '../../property-tax/ptx-utils';
import { TrlWardComponent } from '../dialogs/ward/trl-ward.component';
import { TrlShareComponent, TrlShareKeyComponent } from '../shared/trl-share.component';
import { errorText } from '../trl-utils';

type Tab = 'wards' | 'trades' | 'roads';
const TABS: { key: Tab; label: string }[] = [
  { key: 'wards', label: 'By ward' },
  { key: 'trades', label: 'By trade' },
  { key: 'roads', label: 'By road width' },
];

/**
 * Reports (TRL-T20): the city's licensed share in one sentence and three figures, then the same trades counted three ways, by
 * ward, by trade (its fee class, or each trade) and by the road-width band that sets the fee, lowest share first where it
 * matters. Each table downloads as CSV; a ward opens to what is left to do there, and a trade to its licences.
 */
@Component({
  selector: 'app-trl-reports',
  standalone: true,
  imports: [EmptyStateComponent, ErrorStateComponent, FigureComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, SkeletonRowsComponent,
    TrlShareComponent, TrlShareKeyComponent, TrlWardComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the reports" [todo]="failed()" (retry)="load()" />
    } @else if (c(); as k) {
      <p class="trl-answer">{{ answer() }}</p>
      <div class="pj-figures">
        <pj-figure [label]="'Licence fees collected in ' + k.yearLabel" [value]="short(k.total.fees)" [exact]="whole(k.total.fees)"
          [context]="'With late fees, to ' + date(k.today)" />
        <pj-figure label="Licensed share, whole city" [value]="(k.total.share ?? 0) + '%'" [context]="n(k.total.inForce) + ' of ' + n(k.total.known) + ' trades'" />
        <pj-figure label="Applications past their time limit" [value]="n(k.applicationsLate)"
          [context]="k.applicationsLate ? 'Waiting with the licensing desk' : 'All within their service time'" />
      </div>

      <div class="trl-tabs" role="tablist" aria-label="Reports" (keydown)="tabKey($event)">
        @for (t of tabs; track t.key) {
          <button type="button" role="tab" [id]="'trl-rtab-' + t.key" aria-controls="trl-rpanel" [attr.aria-selected]="tab() === t.key"
            [attr.tabindex]="tab() === t.key ? 0 : -1" (click)="setTab(t.key)">{{ t.label }}</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary trl-tabs-action" [disabled]="downloading()" (click)="download()">
          {{ downloading() ? 'Preparing…' : 'Download CSV' }}</button>
      </div>
      @if (downloadProblem()) { <p class="trl-problem" role="alert">{{ downloadProblem() }}</p> }

      <div id="trl-rpanel" role="tabpanel" [attr.aria-labelledby]="'trl-rtab-' + tab()">
        @switch (tab()) {
          @case ('wards') {
            @let r = wards;
            <section class="ptx-register" aria-labelledby="trl-rw-h">
              <div class="trl-card-head">
                <h2 id="trl-rw-h" class="trl-h">Wards, lowest licensed share first</h2>
                <app-trl-share-key [good]="k.goodShare" />
              </div>
              <div class="ptx-register-bar">
                <pj-filter-bar searchLabel="Search wards" placeholder="Ward name or number" [(query)]="r.search" (search)="r.reload()"
                  [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
              </div>
              @if (r.failed()) {
                <pj-error-state heading="We could not load the wards" (retry)="r.load()" />
              } @else {
                <div class="pj-table-wrap">
                  <table class="pj-table" [attr.aria-busy]="r.loading()">
                    <caption class="pj-sr-only">Wards by licensed share, {{ r.total() }}</caption>
                    <thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num">In force</th><th scope="col" class="pj-num">Not renewed</th>
                      <th scope="col" class="pj-num pj-col-md">Likely unlicensed</th><th scope="col" class="trl-share-col">Licensed share</th>
                      <th scope="col" class="pj-num pj-col-lg">Fees this year</th></tr></thead>
                    @if (r.loading()) {
                      <tbody pjSkeletonRows [rows]="5" [columns]="6" [hideFrom]="{ md: [3, 5], lg: [5] }"></tbody>
                    } @else {
                      <tbody>
                        @for (w of r.rows(); track w.wardId) {
                          <tr class="pj-row">
                            <td><button type="button" class="pj-row-link" (click)="wardId.set(w.wardId)">Ward {{ w.number }}</button><span class="trl-sub">{{ w.name }}</span></td>
                            <td class="pj-num">{{ n(w.inForce) }}</td>
                            <td class="pj-num">{{ n(w.notRenewed) }}@if (w.suspended) { <span class="trl-sub">{{ w.suspended }} suspended</span> }</td>
                            <td class="pj-num pj-col-md">{{ n(w.likely) }}</td>
                            <td><app-trl-share [share]="w.share" [low]="w.low" [good]="k.goodShare" /></td>
                            <td class="pj-num pj-col-lg">{{ short(w.fees) }}</td>
                          </tr>
                        }
                      </tbody>
                    }
                  </table>
                  @if (!r.loading() && !r.rows().length) {
                    <pj-empty-state icon="ri-map-pin-line" [heading]="r.narrowed() ? 'No ward matches' : 'No trades in any ward yet'" [text]="r.narrowed() ? 'Try the ward number.' : ''" />
                  }
                  <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="ward" many="wards"
                    (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
                </div>
              }
            </section>
          }
          @case ('trades') {
            @let r = trades;
            <section class="ptx-register" aria-labelledby="trl-rt-h">
              <div class="trl-card-head">
                <h2 id="trl-rt-h" class="trl-h">{{ by() === 'class' ? 'Fee classes' : 'Trades' }}, in the order the fee schedule lists them</h2>
                <app-trl-share-key [good]="k.goodShare" />
              </div>
              <div class="trl-quick" role="group" aria-label="Count by">
                <button type="button" [attr.aria-pressed]="by() === 'class'" (click)="setBy('class')">Fee class</button>
                <button type="button" [attr.aria-pressed]="by() === 'trade'" (click)="setBy('trade')">Each trade</button>
              </div>
              <div class="ptx-register-bar">
                <pj-filter-bar searchLabel="Search trades" [placeholder]="by() === 'class' ? 'Class name or letter' : 'Trade or class'" [(query)]="r.search"
                  (search)="r.reload()" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
              </div>
              @if (r.failed()) {
                <pj-error-state heading="We could not load the trades" (retry)="r.load()" />
              } @else {
                <div class="pj-table-wrap">
                  <table class="pj-table" [attr.aria-busy]="r.loading()">
                    <caption class="pj-sr-only">Licences by {{ by() === 'class' ? 'fee class' : 'trade' }}, {{ r.total() }}</caption>
                    <thead><tr><th scope="col">{{ by() === 'class' ? 'Fee class' : 'Trade' }}</th><th scope="col" class="pj-num">In force</th>
                      <th scope="col" class="pj-num">Not renewed</th><th scope="col" class="pj-num pj-col-lg">New this year</th>
                      <th scope="col" class="trl-share-col">Licensed share</th><th scope="col" class="pj-num pj-col-md">Fees this year</th></tr></thead>
                    @if (r.loading()) {
                      <tbody pjSkeletonRows [rows]="7" [columns]="6" [hideFrom]="{ md: [3, 5], lg: [3] }"></tbody>
                    } @else {
                      <tbody>
                        @for (t of r.rows(); track t.key) {
                          <tr class="pj-row">
                            <td><button type="button" class="pj-row-link" (click)="openTrade(t)">{{ by() === 'class' ? t.code + ', ' + t.name : t.name }}</button>
                              <span class="trl-sub">{{ by() === 'class' ? (t.examples || '') : 'Class ' + t.code + ', ' + t.className }}</span></td>
                            <td class="pj-num">{{ n(t.inForce) }}</td>
                            <td class="pj-num">{{ n(t.notRenewed) }}</td>
                            <td class="pj-num pj-col-lg">{{ n(t.newThisYear) }}</td>
                            <td><app-trl-share [share]="t.share" [low]="t.low" [good]="k.goodShare" />
                              @if (t.likely) { <span class="trl-sub">{{ t.likely }} likely unlicensed</span> }</td>
                            <td class="pj-num pj-col-md">{{ short(t.fees) }}</td>
                          </tr>
                        }
                      </tbody>
                    }
                  </table>
                  @if (!r.loading() && !r.rows().length) {
                    <pj-empty-state icon="ri-store-2-line" [heading]="r.narrowed() ? 'No trade matches' : 'No licences yet'" [text]="r.narrowed() ? 'Try a shorter word.' : ''" />
                  }
                  <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()"
                    [one]="by() === 'class' ? 'fee class' : 'trade'" [many]="by() === 'class' ? 'fee classes' : 'trades'"
                    (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
                </div>
              }
            </section>
          }
          @case ('roads') {
            <section class="ptx-register" aria-labelledby="trl-rr-h">
              <div class="trl-card-head">
                <h2 id="trl-rr-h" class="trl-h">Road width, in the bands that set the fee</h2>
                <app-trl-share-key [good]="k.goodShare" />
              </div>
              @if (roadsFailed()) {
                <pj-error-state heading="We could not load the roads" (retry)="loadRoads()" />
              } @else if (roads(); as rr) {
                <div class="pj-table-wrap">
                  <table class="pj-table">
                    <caption class="pj-sr-only">Licences by road width</caption>
                    <thead><tr><th scope="col">Road width</th><th scope="col" class="pj-num">In force</th><th scope="col" class="pj-num">Not renewed</th>
                      <th scope="col" class="trl-share-col">Licensed share</th><th scope="col" class="pj-num pj-col-md">Fee per licence</th>
                      <th scope="col" class="pj-num pj-col-lg">Fees this year</th></tr></thead>
                    <tbody>
                      @for (b of rr.items; track b.key) {
                        <tr>
                          <td><b>{{ b.name }}</b></td>
                          <td class="pj-num">{{ n(b.inForce) }}</td>
                          <td class="pj-num">{{ n(b.notRenewed) }}</td>
                          <td><app-trl-share [share]="b.share" [low]="b.low" [good]="k.goodShare" /></td>
                          <td class="pj-num pj-col-md">{{ whole(b.averageFee) }}</td>
                          <td class="pj-num pj-col-lg">{{ short(b.fees) }}</td>
                        </tr>
                      }
                    </tbody>
                  </table>
                </div>
                <p class="trl-note">{{ rr.note }} Fee per licence is this year's fees for each licence in force.</p>
              } @else {
                <pj-skeleton shape="block" height="160px" />
              }
            </section>
            @let g = gaps;
            <section class="ptx-register" aria-labelledby="trl-rg-h">
              <div class="trl-card-head">
                <h2 id="trl-rg-h" class="trl-h">Widths measured that differ, for Town Planning</h2>
                <button type="button" class="pj-btn pj-btn-secondary" [disabled]="downloading() || !g.total()" (click)="downloadGaps()">Download for Town Planning</button>
              </div>
              <div class="ptx-register-bar">
                <pj-filter-bar searchLabel="Search roads" placeholder="Road, ward or number" [(query)]="g.search" (search)="g.reload()" [showFilters]="false"
                  [updatedAt]="g.loadedAt()" (refresh)="g.load()" />
              </div>
              @if (g.failed()) {
                <pj-error-state heading="We could not load the differences" (retry)="g.load()" />
              } @else {
                <div class="pj-table-wrap">
                  <table class="pj-table" [attr.aria-busy]="g.loading()">
                    <caption class="pj-sr-only">Road widths that differ, {{ g.total() }}</caption>
                    <thead><tr><th scope="col">Road</th><th scope="col" class="pj-num">Given</th><th scope="col" class="pj-num">On the map</th>
                      <th scope="col" class="pj-num">Measured</th><th scope="col" class="pj-col-md">Measured by</th></tr></thead>
                    @if (g.loading()) {
                      <tbody pjSkeletonRows [rows]="3" [columns]="5" [hideFrom]="{ md: [4], lg: [] }"></tbody>
                    } @else {
                      <tbody>
                        @for (x of g.rows(); track x.ref) {
                          <tr>
                            <td><b>{{ x.road || 'Road not named' }}</b><span class="trl-sub">Ward {{ x.wardNumber }} · <span class="pj-mono">{{ x.ref }}</span></span></td>
                            <td class="pj-num">{{ x.givenFt ? x.givenFt + ' ft' : '' }}</td>
                            <td class="pj-num">{{ x.mapFt ? x.mapFt + ' ft' : 'Not mapped' }}@if (x.mapApproximate) { <span class="trl-sub">approximate</span> }</td>
                            <td class="pj-num"><b>{{ x.measuredFt }} ft</b></td>
                            <td class="pj-col-md">{{ x.measuredBy }}<span class="trl-sub">{{ date(x.measuredOn) }}</span></td>
                          </tr>
                        }
                      </tbody>
                    }
                  </table>
                  @if (!g.loading() && !g.rows().length) {
                    <pj-empty-state icon="ri-road-map-line" [heading]="g.narrowed() ? 'No road matches' : 'No difference found yet'"
                      [text]="g.narrowed() ? 'Try a shorter word.' : 'Widths measured at applications and visits show here when they differ.'" />
                  }
                  <pj-pagination [loading]="g.loading()" [total]="g.total()" [skip]="g.skip()" [limit]="g.limit()" one="road" many="roads"
                    (skipChange)="g.setSkip($event)" (limitChange)="g.setLimit($event)" />
                </div>
              }
            </section>
          }
        }
      </div>
      @if (tab() !== 'roads') { <p class="trl-note">{{ k.note }}</p> }
      <app-trl-ward [open]="!!wardId()" [wardId]="wardId()" [permissions]="access().permissions" (closed)="wardId.set('')" (navigate)="navigate.emit($event)" />
    } @else {
      <div class="trl-card" aria-busy="true"><pj-skeleton width="55%" height="28px" /><pj-skeleton shape="block" height="260px" /></div>
    }
  `,
})
export class TrlReportsComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly tabs = TABS;
  readonly tab = signal<Tab>('wards');
  readonly by = signal<'class' | 'trade'>('class');
  readonly c = signal<TrlCityReport | null>(null);
  readonly roads = signal<{ items: TrlRoadReport[]; note: string } | null>(null);
  readonly roadsFailed = signal(false);
  readonly failed = signal('');
  readonly wardId = signal('');
  readonly downloading = signal(false);
  readonly downloadProblem = signal('');
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');
  readonly short = moneyShort;
  readonly whole = moneyWhole;
  readonly date = dateText;

  readonly wards = new PjRegister<TrlWardReport>((q) => this.trl.get<PjPage<TrlWardReport>>('/reports/wards', q), {});
  readonly trades = new PjRegister<TrlTradeReport>((q) => this.trl.get<PjPage<TrlTradeReport>>('/reports/trades', { ...q, by: this.by() }), {});

  readonly gaps = new PjRegister<TrlRoadGap>((q) => this.trl.get<PjPage<TrlRoadGap>>('/reports/road-widths', q), {});

  downloadGaps(): void {
    this.downloading.set(true);
    this.downloadProblem.set('');
    this.trl.blob('/reports/road-widths/export').subscribe({
      next: (b) => {
        this.downloading.set(false);
        saveBlob(b, 'road-widths.csv');
      },
      error: (e) => {
        this.downloading.set(false);
        this.downloadProblem.set(errorText(e));
      },
    });
  }

  readonly answer = computed(() => {
    const k = this.c()!;
    const t = k.total;
    if (t.share === null) return 'No trades are on the register yet.';
    const wards = k.belowGood ? ` ${k.belowGood} of ${k.wardCount} wards are below ${k.goodShare}%` + (k.lowest ? `, lowest Ward ${k.lowest.number}, ${k.lowest.name}, at ${k.lowest.share}%.` : '.')
      : ` Every ward is at ${k.goodShare}% or more.`;
    return `${t.share}% of the ${this.n(t.known)} trades the city knows of hold a licence for ${k.yearLabel}.` + wards;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.trl.get<TrlCityReport>('/reports/city').subscribe({ next: (c) => this.c.set(c), error: (e) => this.failed.set(errorText(e)) });
    this.wards.load();
  }

  setTab(t: Tab): void {
    this.tab.set(t);
    if (t === 'trades' && !this.trades.loadedAt()) this.trades.load();
    if (t === 'roads' && !this.roads()) {
      this.loadRoads();
      this.gaps.load();
    }
  }

  setBy(by: 'class' | 'trade'): void {
    if (this.by() === by) return;
    this.by.set(by);
    this.trades.search.set('');
    this.trades.reload();
  }

  loadRoads(): void {
    this.roadsFailed.set(false);
    this.trl.get<{ items: TrlRoadReport[]; note: string }>('/reports/roads').subscribe({ next: (r) => this.roads.set(r), error: () => this.roadsFailed.set(true) });
  }

  /** A fee class opens the register narrowed to it; a single trade opens it searched for that trade. */
  openTrade(t: TrlTradeReport): void {
    this.navigate.emit(this.by() === 'class' ? `trades?classCode=${t.code}` : `trades?search=${encodeURIComponent(t.name)}`);
  }

  download(): void {
    const by = this.tab() === 'wards' ? 'ward' : this.tab() === 'roads' ? 'road' : this.by();
    this.downloading.set(true);
    this.downloadProblem.set('');
    this.trl.blob(`/reports/export?by=${by}`).subscribe({
      next: (b) => {
        this.downloading.set(false);
        saveBlob(b, `trade-licences-by-${by}.csv`);
      },
      error: (e) => {
        this.downloading.set(false);
        this.downloadProblem.set(errorText(e));
      },
    });
  }

  tabKey(event: KeyboardEvent): void {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    if (!(event.target as HTMLElement).matches('[role="tab"]')) return;
    event.preventDefault();
    const i = TABS.findIndex((t) => t.key === this.tab());
    const next = TABS[(i + (event.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length].key;
    this.setTab(next);
    document.getElementById(`trl-rtab-${next}`)?.focus();
  }
}
