import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { WaterAccess } from '../../../core/models/water.model';
import { WaterPerformance } from '../../../core/models/water-network.model';
import { WaterService } from '../../../core/services/water.service';
import { moneyExact, moneyWhole } from '../../../shared/format/pj-format';
import { PJ_UI } from '../../../shared/ui';
import { dateText, hoursText, plural } from '../call-utils';
import { klText, monthName, percentText } from '../network-utils';
import { downloadCsv, todayIso } from '../water-utils';

/** Water's performance on one page: dues, metering, losses, and whether promised times are kept (SRS WTR-FR-031). */
@Component({
  selector: 'app-water-performance',
  standalone: true,
  imports: [...PJ_UI, FormsModule, RouterLink],
  template: `
    <form class="ptx-register-bar wtr-period" (submit)="$event.preventDefault(); load()">
      <pj-field label="From"><input class="pj-input" type="date" name="from" [max]="to" [(ngModel)]="from" /></pj-field>
      <pj-field label="To"><input class="pj-input" type="date" name="to" [min]="from" [max]="today" [(ngModel)]="to" /></pj-field>
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="loading() || !from || !to || from > to" [attr.aria-busy]="loading()">Show</button>
      @if (d()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download</button> }
    </form>
    @if (failed()) { <pj-error-state heading="We could not work out the figures" (retry)="load()" /> }
    @else if (d(); as p) {
      <div class="pj-figures">
        <pj-figure label="Collected of what was due" [value]="percentText(p.dcb.efficiencyPercent)" [context]="whole(p.dcb.total.collection) + ' collected, ' + whole(p.dcb.total.closing) + ' still due'" />
        <pj-figure label="Calls fixed in time" [value]="percentText(p.callSla.withinPercent)" [context]="p.callSla.calls ? p.callSla.late + ' of ' + plural(p.callSla.calls, 'call') + ' late' : 'No calls in this period'" />
        <pj-figure label="Connections with a meter" [value]="percentText(p.metering.percent)" [context]="p.metering.metered + ' of ' + plural(p.metering.connections, 'connection')" />
      </div>
      <section class="ptx-home-panel wtr-section" aria-labelledby="perf-dcb">
        <h2 class="wtr-block-title" id="perf-dcb">Demand, collection and balance</h2>
        <div class="pj-table-wrap"><table class="pj-table">
          <thead><tr><th scope="col">Head</th><th scope="col" class="pj-num">Opening</th><th scope="col" class="pj-num">Demand</th><th scope="col" class="pj-num">Collected</th><th scope="col" class="pj-num pj-col-md">Moved or corrected</th><th scope="col" class="pj-num">Closing</th></tr></thead>
          <tbody>@for (r of p.dcb.rows; track r.code) { <tr><td>{{ r.name }}</td><td class="pj-num">{{ money(r.opening) }}</td><td class="pj-num">{{ money(r.demand) }}</td><td class="pj-num">{{ money(r.collection) }}</td><td class="pj-num pj-col-md">{{ money(r.adjustments) }}</td><td class="pj-num">{{ money(r.closing) }}</td></tr> }
            <tr class="wtr-total"><th scope="row">Total</th><td class="pj-num">{{ money(p.dcb.total.opening) }}</td><td class="pj-num">{{ money(p.dcb.total.demand) }}</td><td class="pj-num">{{ money(p.dcb.total.collection) }}</td><td class="pj-num pj-col-md">{{ money(p.dcb.total.adjustments) }}</td><td class="pj-num">{{ money(p.dcb.total.closing) }}</td></tr></tbody>
        </table></div>
      </section>
      <div class="pj-cols even">
        <section class="ptx-home-panel wtr-section" aria-labelledby="perf-loss">
          <div class="wtr-section-head"><h2 class="wtr-block-title" id="perf-loss">Water lost by DMA{{ p.losses.month ? ', ' + monthName(p.losses.month) : '' }}</h2>@if (can('losses.view')) { <a class="pj-link" routerLink="/modules/wtr/losses/balance">Water balance</a> }</div>
          @if (p.losses.rows.length) {
            <ul class="wtr-lines">@for (r of lossRows(p); track r.area.id) { <li><span>{{ r.area.name }}<span class="ptx-cell-note">{{ r.lossPercent == null ? (r.missing === 'NO_BILLS' ? 'No bills for the month' : 'No bulk meter') : klText(r.lossKl) + ' lost' }}</span></span><pj-tag [tone]="r.lossPercent == null ? 'neutral' : r.high ? 'problem' : 'done'">{{ r.lossPercent == null ? 'Not known' : percentText(r.lossPercent) + (r.high ? ', high' : '') }}</pj-tag></li> }</ul>
            <p class="ptx-muted">Above {{ p.losses.alertPercent }}% counts as high.</p>
          } @else { <p class="ptx-muted">No month has been worked out yet. It needs bulk meter readings and bills.</p> }
        </section>
        <section class="ptx-home-panel wtr-section" aria-labelledby="perf-meter">
          <h2 class="wtr-block-title" id="perf-meter">Meters by DMA</h2>
          @for (r of p.metering.byDma; track r.dma?.id || '') { <pj-progress [label]="(r.dma?.name || 'In no DMA') + ' (' + r.metered + ' of ' + r.connections + ')'" [value]="r.percent || 0" /> } @empty { <p class="ptx-muted">No connections.</p> }
        </section>
        <section class="ptx-home-panel wtr-section" aria-labelledby="perf-ward">
          <h2 class="wtr-block-title" id="perf-ward">Collected of what was due, by ward</h2>
          @for (r of p.efficiencyByWard; track $index) { <pj-progress [label]="'Ward ' + (r.wardNumber ?? '–') + (r.wardName ? ' · ' + r.wardName : '')" [value]="r.percent || 0" /> } @empty { <p class="ptx-muted">Nothing was due in this period.</p> }
        </section>
        <section class="ptx-home-panel wtr-section" aria-labelledby="perf-conn">
          <h2 class="wtr-block-title" id="perf-conn">New connections</h2>
          <dl class="wtr-kv">
            <div><dt>Given in this period</dt><dd>{{ p.connectionSla.done }}@if (p.connectionSla.done) { <span class="ptx-cell-note">{{ p.connectionSla.within }} in time ({{ percentText(p.connectionSla.withinPercent) }})</span> }</dd></div>
            <div><dt>Took on average</dt><dd>{{ p.connectionSla.averageDays == null ? '–' : plural(p.connectionSla.averageDays, 'day') }}</dd></div>
            <div><dt>Waiting now</dt><dd>{{ p.connectionSla.waiting }}@if (p.connectionSla.late) { <span class="ptx-cell-note wtr-late">{{ p.connectionSla.late }} past the time for its step</span> }</dd></div>
          </dl>
        </section>
      </div>
      <section class="ptx-home-panel wtr-section" aria-labelledby="perf-calls">
        <h2 class="wtr-block-title" id="perf-calls">Calls for service</h2>
        @if (p.callSla.rows.length) {
          <div class="pj-table-wrap"><table class="pj-table">
            <thead><tr><th scope="col">Kind of call</th><th scope="col" class="pj-num">Calls</th><th scope="col" class="pj-num pj-col-md">Allowed</th><th scope="col" class="pj-num pj-col-md">Took on average</th><th scope="col" class="pj-num">Late</th><th scope="col" class="pj-num">In time</th></tr></thead>
            <tbody>@for (r of p.callSla.rows; track r.callCode) { <tr><td>{{ r.nameEn }}</td><td class="pj-num">{{ r.calls }}</td><td class="pj-num pj-col-md">{{ r.allowedHours ? hoursText(r.allowedHours) : '–' }}</td><td class="pj-num pj-col-md">{{ r.averageHours == null ? '–' : r.averageHours < 1 ? 'Under an hour' : hoursText(r.averageHours) }}</td><td class="pj-num" [class.wtr-late]="r.late">{{ r.late }}</td><td class="pj-num">{{ percentText(r.withinPercent) }}</td></tr> }</tbody>
          </table></div>
        } @else { <p class="ptx-muted">No calls in this period.</p> }
      </section>
      <section class="ptx-home-panel wtr-section" aria-labelledby="perf-owe">
        <div class="wtr-section-head"><h2 class="wtr-block-title" id="perf-owe">Largest dues today</h2><a class="pj-link" routerLink="/modules/wtr/arrears/ageing">All {{ plural(p.defaulterCount, 'defaulter') }}</a></div>
        @if (p.defaulters.length) {
          <div class="pj-table-wrap"><table class="pj-table">
            <thead><tr><th scope="col">Connection</th><th scope="col" class="pj-col-md">Ward</th><th scope="col" class="pj-num">Oldest</th><th scope="col" class="pj-num">Owes</th></tr></thead>
            <tbody>@for (r of p.defaulters; track r.consumerNo) { <tr><td><a class="pj-row-link" routerLink="/modules/wtr/connections" [queryParams]="{ consumerNo: r.consumerNo }">{{ r.consumerName }}</a><span class="pj-cell-sub">{{ r.consumerNo }}</span></td><td class="pj-col-md">{{ r.wardNumber }} · {{ r.wardName }}</td><td class="pj-num">{{ plural(r.oldestAgeDays, 'day') }}</td><td class="pj-num">{{ money(r.totalDue) }}</td></tr> }</tbody>
          </table></div>
        } @else { <p class="ptx-muted">Nobody owes anything.</p> }
      </section>
      <p class="ptx-muted">From {{ dateText(p.from) }} to {{ dateText(p.to) }}. Metering, waiting applications and dues are as they stand today.</p>
    } @else { <p class="ptx-muted" role="status">Working out the figures…</p> }
  `,
})
export class WaterPerformanceComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly plural = plural;
  readonly dateText = dateText;
  readonly hoursText = hoursText;
  readonly klText = klText;
  readonly percentText = percentText;
  readonly monthName = monthName;
  readonly money = (v: string | number) => moneyExact(Number(v));
  readonly whole = (v: string | number) => moneyWhole(Number(v));
  readonly today = todayIso();
  readonly d = signal<WaterPerformance | null>(null);
  readonly failed = signal(false);
  readonly loading = signal(false);
  to = this.today;
  from = `${Number(this.today.slice(5, 7)) >= 4 ? this.today.slice(0, 4) : Number(this.today.slice(0, 4)) - 1}-04-01`;  // the financial year

  ngOnInit(): void {
    this.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  /** The DMA losing the largest share first; those not known last. */
  lossRows(p: WaterPerformance) {
    return [...p.losses.rows].sort((a, b) => (b.lossPercent ?? -1e9) - (a.lossPercent ?? -1e9));
  }

  load(): void {
    this.failed.set(false);
    this.loading.set(true);
    this.water.get<WaterPerformance>('/performance', { from: this.from, to: this.to }).subscribe({ next: (d) => { this.d.set(d); this.loading.set(false); }, error: () => { this.failed.set(true); this.loading.set(false); } });
  }

  download(): void {
    const p = this.d()!;
    const row = (part: string, name: string, measure: string, value: unknown) => ({ part, name, measure, value: value ?? '' });
    const rows = [
      ...p.dcb.rows.flatMap((r) => (['opening', 'demand', 'collection', 'adjustments', 'closing'] as const).map((k) => row('Demand, collection, balance', r.name, k, r[k]))), row('Demand, collection, balance', 'City', 'collected percent', p.dcb.efficiencyPercent),
      ...p.metering.byDma.map((r) => row('Metering', r.dma?.name || 'In no DMA', 'metered percent', r.percent)), ...p.losses.rows.map((r) => row(`Water lost ${p.losses.month}`, r.area.name, 'lost percent', r.lossPercent)),
      ...p.efficiencyByWard.map((r) => row('Collection by ward', `${r.wardNumber ?? ''} ${r.wardName ?? ''}`.trim(), 'collected percent', r.percent)), row('New connections', 'City', 'in time percent', p.connectionSla.withinPercent),
      ...p.callSla.rows.map((r) => row('Calls for service', r.nameEn, 'in time percent', r.withinPercent)),
    ];
    downloadCsv(`water-performance-${p.from}-to-${p.to}.csv`, rows, [{ key: 'part', label: 'Part' }, { key: 'name', label: 'Name' }, { key: 'measure', label: 'Measure' }, { key: 'value', label: 'Value' }]);
  }
}
