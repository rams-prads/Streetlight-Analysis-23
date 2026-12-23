import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { CityBalance, WaterBalance } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { whenText } from '../../call-utils';
import { WaterDriveFormComponent } from '../../dialogs/losses/water-drive-form.component';
import { klText, monthName, pastMonths, percentText } from '../../network-utils';
import { errorText } from '../../water-utils';

type BalancePage = Page<WaterBalance> & { month: string; alertPercent: number; unmeteredKlPerMonth: Record<string, number>; city: CityBalance; trend: CityBalance[] };

/** Water put in against water accounted for, month by month: where it is being lost (SRS WTR-FR-022). */
@Component({
  selector: 'app-water-balance',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterDriveFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (page(); as p) {
      <div class="pj-figures">
        <pj-figure label="Water lost in the city" [value]="percentText(p.city.lossPercent)" [context]="klText(p.city.lossKl) + ' of ' + klText(p.city.inflowKl) + ' in ' + monthName(p.month)" />
        <pj-figure label="DMAs that can be worked out" [value]="p.city.dmas + ' of ' + p.city.ofDmas" context="The rest have no bulk meter readings or no bills for the month" />
      </div>
      @if (trend().length > 1) {
        <section class="ptx-home-panel wtr-section" aria-labelledby="bal-trend">
          <h2 class="wtr-block-title" id="bal-trend">Water lost each month, as a share of water put in</h2>
          <ol class="wtr-trend">
            @for (t of trend(); track t.month) { <li [class.now]="t.month === p.month"><b>{{ percentText(t.lossPercent) }}</b><span class="wtr-trend-bar" [style.height.%]="height(t)" aria-hidden="true"></span><span>{{ monthName(t.month, 'short') }}</span></li> }
          </ol>
        </section>
      }
    }
    <section class="ptx-register" aria-label="Water balance by area">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search areas" placeholder="Zone or DMA" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        <select class="pj-input short" aria-label="Month" (change)="r.setFilter('month', $any($event.target).value)">@for (m of months; track m.value) { <option [value]="m.value" [selected]="m.value === r.filters().month">{{ m.label }}</option> }</select>
        <select class="pj-input short" aria-label="Show" (change)="r.setFilter('kind', $any($event.target).value)"><option value="DMA">By DMA</option><option value="ZONE">By pressure zone</option></select>
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="run()" [disabled]="running()" [attr.aria-busy]="running()"><app-icon name="ri-loop-right-line" [size]="18"></app-icon> Work out {{ monthName(r.filters().month) }}</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the balance" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Water balance for {{ monthName(r.filters().month) }}, {{ r.total() }} areas</caption>
            <thead><tr><th scope="col">Area</th><th scope="col" class="pj-num">Put in</th><th scope="col" class="pj-num pj-col-md">Billed</th><th scope="col" class="pj-num pj-col-lg">Allowed, not billed</th><th scope="col" class="pj-num">Lost</th><th scope="col">Share lost</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="5" [columns]="6" [hideFrom]="{ md: [2], lg: [3] }"></tbody> } @else {
              <tbody>
                @for (b of r.rows(); track b.area.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.area?.id === b.area.id">
                    <td><button type="button" class="pj-row-link" (click)="open(b)">{{ b.area.name }}</button>@if (b.pressureZone) { <span class="ptx-cell-note">{{ b.pressureZone.name }}</span> }</td>
                    <td class="pj-num">{{ klText(b.inflowKl) }}@if (b.inflowKl && b.daysRead < b.days) { <span class="ptx-cell-note">{{ b.daysRead }} of {{ b.days }} days read</span> }</td>
                    <td class="pj-num pj-col-md">{{ klText(billed(b)) }}</td>
                    <td class="pj-num pj-col-lg">{{ klText(b.unbilledKl) }}</td>
                    <td class="pj-num">{{ klText(b.lossKl) }}</td>
                    <td>
                      @if (b.missing) { <pj-tag tone="neutral">{{ b.missing === 'NO_METER' ? 'No bulk meter' : 'No bills yet' }}</pj-tag> }
                      @else if (b.checkMeters) { <pj-tag tone="pending">Check the meters</pj-tag> }
                      @else { <pj-tag [tone]="b.high ? 'problem' : 'done'">{{ percentText(b.lossPercent) }}{{ b.high ? ', high' : '' }}</pj-tag> }
                      @if (b.driveNo) { <span class="ptx-cell-note">Being searched</span> }
                    </td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-scales-3-line" [heading]="r.narrowed() ? 'Nothing for this month' : 'Not worked out yet'" text="It is worked out by itself once a month is over. An officer can also work it out again after late readings or bills." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="area" many="areas" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    @if (page(); as p) { <p class="ptx-muted">A connection with no working meter counts as {{ guesses(p.unmeteredKlPerMonth) }}. A loss above {{ p.alertPercent }}% is marked high.</p> }
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.area?.name || ''" (closed)="r.closePanel()">
      <pj-summary-list [rows]="facts()" />
      @if (history().length > 1) {
        <h3 class="wtr-block-title">Earlier months</h3>
        <ul class="wtr-lines">@for (h of history(); track h.month) { <li><span>{{ monthName(h.month) }}</span><b>{{ percentText(h.lossPercent) }}</b><span class="ptx-muted">{{ klText(h.lossKl) }}</span></li> }</ul>
      }
      <div pjPanelFoot class="pj-btn-row">@if (canManage && r.panelRow()?.kind === 'DMA' && !r.panelRow()?.driveNo) { <button type="button" class="pj-btn pj-btn-main" (click)="search()">Search it for leaks</button> }</div>
    </pj-side-panel>
    @if (starting(); as s) { <app-water-drive-form [from]="s" (closed)="started($event)" /> }
  `,
})
export class WaterBalanceComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly klText = klText;
  readonly percentText = percentText;
  readonly monthName = monthName;
  readonly months = pastMonths(12);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly page = signal<BalancePage | null>(null);
  readonly running = signal(false);
  readonly history = signal<WaterBalance[]>([]);
  readonly starting = signal<{ areaId: string; name: string; month: string; percent: number | null } | null>(null);
  readonly list = new PtxRegister<WaterBalance, { month: string; kind: string }>((q) => this.water.get<BalancePage>('/losses/balances', q).pipe(tap((p) => this.page.set(p))), { month: this.months[0].value, kind: 'DMA' }, {});
  /** "15 kL a month if domestic, 30 kL if non-domestic": the city's own figure for each kind of use. */
  guesses(by: Record<string, number>): string {
    return Object.entries(by).map(([k, kl], i) => `${klText(kl)}${i ? '' : ' a month'} if ${k.toLowerCase().replace(/_/g, '-')}`).join(', ');
  }

  readonly trend = computed(() => (this.page()?.trend || []).filter((t) => t.lossPercent != null));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const b = this.list.panelRow();
    if (!b) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Month', value: monthName(b.month) }, { label: 'Put in', value: b.inflowKl ? `${klText(b.inflowKl)}, read on ${b.daysRead} of ${b.days} days` : 'No bulk meter readings' }, { label: 'Billed by meter', value: klText(b.meteredKl) },
      { label: 'Billed without a meter', value: klText(b.unmeteredKl) }, { label: 'Allowed, not billed', value: klText(b.unbilledKl) }, { label: 'Lost', value: `${klText(b.lossKl)} (${percentText(b.lossPercent)})` },
      { label: 'Connections billed', value: `${b.billedConnections} of ${b.connections}` }, { label: 'Worked out', value: whenText(b.computedAt) },
    ];
    if (b.checkMeters) rows.push({ label: 'Check', value: 'More water is billed than was put in. A bulk meter or its readings are wrong.' });
    if (b.driveNo) rows.push({ label: 'Search', value: b.driveNo, mono: true });
    return rows;
  });

  ngOnInit(): void {
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('losses.manage');
  }

  billed(b: WaterBalance): number {
    return Number(b.meteredKl) + Number(b.unmeteredKl);
  }

  height(t: CityBalance): number {
    return Math.max((t.lossPercent! / Math.max(...this.trend().map((x) => x.lossPercent!), 1)) * 100, 2);
  }

  open(b: WaterBalance): void {
    this.list.open(b);
    this.history.set([]);
    this.water.get<{ months: WaterBalance[] }>(`/losses/balances/${b.area.id}`).subscribe({ next: (h) => this.list.panelRow()?.area.id === b.area.id && this.history.set(h.months), error: () => undefined });
  }

  run(): void {
    const month = this.list.filters().month;
    this.running.set(true);
    this.water.post<{ message?: string }>('/losses/balances', { month }).subscribe({
      next: () => { this.running.set(false); this.notice.set({ tone: 'ok', text: `The balance of ${monthName(month)} is worked out from the readings and bills held now.` }); this.list.load(); },
      error: (e) => { this.running.set(false); this.notice.set({ tone: 'error', text: `Not worked out: ${errorText(e)}` }); },
    });
  }

  search(): void {
    const b = this.list.panelRow()!;
    this.list.closePanel();
    this.starting.set({ areaId: b.area.id, name: b.area.name, month: b.month, percent: b.lossPercent });
  }

  started(d: { driveNo: string; area: { name: string } } | null): void {
    this.starting.set(null);
    if (!d) return;
    this.notice.set({ tone: 'ok', text: `${d.driveNo} is searching ${d.area.name}. What the crew finds is logged under it.` });
    this.list.load();
  }
}
