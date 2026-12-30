import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvNamedValue, InvOptions, InvReport } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { dateText, moneyShort, moneyWhole, plural } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { downloadCsv, printArea } from '../../property-tax/ptx-utils';
import { UchChartComponent, UchColumn } from '../../user-charges/parts/uch-chart.component';
import { monthFrom, monthOptions } from '../../user-charges/uch-utils';
import { offText, rateText } from '../inv-care';
import { NEED_TEXT, count, num, qty, rupees } from '../inv-utils';
import { percentText, reportRows } from '../inv-report';

/** The report (SRS INV-FR-017): stock value, what ran out, what does not move, requests met, buying by route, fuel, checks and disposal. */
@Component({
  selector: 'app-inv-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule, UchChartComponent],
  template: `
    <form class="ptx-register-bar uch-period no-print" (submit)="$event.preventDefault(); load()">
      <pj-field label="From"><select class="pj-input" name="from" [(ngModel)]="from">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <pj-field label="To"><select class="pj-input" name="to" [(ngModel)]="to">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="loading() || from > to" [attr.aria-busy]="loading()">Show</button>
      @if (d()) { <span class="uch-period-out"><button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download the figures</button><button type="button" class="pj-btn pj-btn-secondary" (click)="print()" title="Print the report, or save it as a PDF">Print the report</button></span> }
    </form>
    @if (problem()) { <pj-error-state heading="We could not work out the report" [todo]="problem()" (retry)="load()" /> }
    @else if (d(); as r) {
      <div class="uch-report ptx-print-area" [attr.aria-busy]="loading()">
      <header class="uch-report-head"><b>{{ frame.cityName() }}</b><h1>Stores report</h1><p>{{ period(r) }}. Printed on {{ printed }}.</p></header>
      @if (off().length) { <div class="ptx-alert error" role="alert"><b>The books do not agree.</b> <ul class="inv-off-books">@for (x of off(); track x) { <li>{{ x }}</li> }</ul></div> }
      <div class="pj-figures uch-figures">
        <pj-figure label="Stock is worth" [value]="short(r.value.now)" [exact]="rupees(r.value.now)" [context]="plural(r.value.items, 'item') + ' in stock today'" />
        <pj-figure label="Requests met in time" [value]="pc(r.requests.inTimePercent)" [context]="met(r)" />
        <pj-figure label="Items that ran out" [value]="'' + r.out.ranOut" [context]="r.out.now + ' of ' + r.out.watched + ' have none to give today'" />
        <pj-figure label="Bought through GeM" [value]="pc(r.buying.gemPercent)" [context]="short(r.buying.gemValue) + ' of ' + short(r.buying.value) + ' ordered'" />
      </div>
      <section class="uch-card" aria-labelledby="ir-m">
        <div class="uch-block-head"><h2 id="ir-m">Bought and given out, month by month</h2><p class="ptx-muted">Under each month: what the stock was worth at its end</p></div>
        <app-uch-chart [columns]="byMonth()" [series]="['Bought', 'Given out']" about="The value bought and given out in each month" first="Month" noteHead="Worth at its end" />
      </section>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="ir-k"><h2 id="ir-k">What the stock is</h2><ul class="uch-bars">@for (x of kinds(); track x.code) { <li><span>{{ x.name }}</span><b [title]="rupees(x.value)">{{ whole(x.value) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="x.share"></i></div></li> } @empty { <li class="ptx-muted">Nothing is in stock.</li> }</ul></section>
        <div class="inv-stack">
          <section class="uch-card" aria-labelledby="ir-s"><h2 id="ir-s">Where it lies</h2><ul class="uch-bars">@for (x of places(); track x.code) { <li><span>{{ x.name }}</span><b [title]="rupees(x.value)">{{ whole(x.value) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="x.share"></i></div></li> } @empty { <li class="ptx-muted">Nothing is in stock.</li> }</ul></section>
          <section class="uch-card" aria-labelledby="ir-g"><h2 id="ir-g">Who it was given to</h2><ul class="uch-bars">@for (x of takers(); track x.code) { <li><span>{{ x.name }}</span><b [title]="rupees(x.value)">{{ whole(x.value) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="x.share"></i></div></li> } @empty { <li class="ptx-muted">Nothing was given out in these months.</li> }</ul></section>
        </div>
      </div>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="ir-o"><div class="uch-block-head"><h2 id="ir-o">Items that ran out</h2>@if (r.out.now) { <button type="button" class="pj-link no-print" (click)="navigate.emit('items?standing=OUT')">All with none left</button> }</div>
          <ul class="uch-lines">@for (x of r.out.items; track x.code) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('items/' + x.code)">{{ x.name }}</button><small>{{ need[x.need] }}, {{ x.onOrder > 0 ? qty(x.onOrder, x.unit) + ' on order' : 'nothing on order' }}</small></div><span [class.uch-bad]="x.outNow">{{ without(x) }}</span></li> } @empty { <li class="ptx-muted">Nothing ran out in these months.</li> }</ul></section>
        <section class="uch-card" aria-labelledby="ir-i"><div class="uch-block-head"><h2 id="ir-i">Items that do not move</h2>@if (r.slow.count > r.slow.items.length) { <button type="button" class="pj-link no-print" (click)="navigate.emit('items?standing=IDLE')">All {{ r.slow.count }}</button> }</div>
          <p class="ptx-muted">{{ r.slow.count ? plural(r.slow.count, 'item') + ' worth ' + whole(r.slow.value) + ', none given for ' + r.slow.after + ' days' : 'Every item in stock was given out in the last ' + r.slow.after + ' days, or came in them.' }}</p>
          <ul class="uch-lines">@for (x of r.slow.items; track x.code) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('items/' + x.code)">{{ x.name }}</button><small>{{ qty(x.held, x.unit) }}, {{ x.lastGiven ? 'last given ' + date(x.lastGiven) : 'never given' }}</small></div><span [title]="rupees(x.value)">{{ whole(x.value) }}</span></li> }</ul></section>
      </div>
      <section class="uch-block" aria-labelledby="ir-r"><div class="uch-block-head"><h2 id="ir-r">Requests, by department</h2><p class="ptx-muted">{{ speed(r) }}</p></div>
        @if (r.requests.departments.length) { <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Department</th><th scope="col" class="pj-num">Asked</th><th scope="col" class="pj-num">Given</th><th scope="col" class="pj-num pj-col-md">Waiting</th><th scope="col" class="pj-num">Late</th><th scope="col">Met in time</th></tr></thead>
          <tbody>@for (x of r.requests.departments; track x.code) { <tr><td>{{ x.name }}</td><td class="pj-num">{{ x.asked }}</td><td class="pj-num">{{ x.given }}</td><td class="pj-num pj-col-md">{{ x.waiting }}</td><td class="pj-num">{{ x.late }}</td><td><div class="ptx-bar-row"><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="x.percent || 0"></i></div><span>{{ pc(x.percent) }}</span></div></td></tr> }</tbody></table></div> }</section>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="ir-b"><h2 id="ir-b">How it was bought</h2>
          <ul class="uch-bars">@for (x of routes(); track x.code) { <li><span>{{ x.name }} <small class="ptx-muted">{{ plural(x.orders, 'order') }}</small></span><b [title]="rupees(x.value)">{{ whole(x.value) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="x.share"></i></div></li> } @empty { <li class="ptx-muted">Nothing was ordered in these months.</li> }</ul>
          <pj-summary-list [rows]="deliveries()" /></section>
        <section class="uch-card" aria-labelledby="ir-c"><div class="uch-block-head"><h2 id="ir-c">Checks of the stores</h2><p class="ptx-muted">{{ r.checks.checked }} of {{ r.checks.stores.length }} checked this year</p></div>
          <ul class="uch-lines">@for (s of r.checks.stores; track s.code) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('counts?store=' + s.code)">{{ s.name }}</button><small>{{ s.due ? plural(s.due, 'item') + ' to be counted' : 'No regular count is due' }}</small></div><span [class.uch-bad]="!s.thisYear">{{ s.thisYear ? 'Checked ' + date(s.yearlyOn) : s.yearlyOn ? 'Last checked ' + date(s.yearlyOn) : 'Not checked yet' }}</span></li> }</ul>
          <pj-summary-list [rows]="counted()" /></section>
      </div>
      <section class="uch-block" aria-labelledby="ir-f"><div class="uch-block-head"><h2 id="ir-f">Fuel, by vehicle</h2><p class="ptx-muted">{{ fuelled(r) }}</p></div>
        @if (r.fuel.vehicles.length) { <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Vehicle</th><th scope="col" class="pj-num pj-col-md">Fuel</th><th scope="col" class="pj-num">Cost</th><th scope="col" class="pj-col-lg">Normal</th><th scope="col">Did</th><th scope="col">Against normal</th></tr></thead>
          <tbody>@for (v of r.fuel.vehicles; track v.regNo) { <tr><td><button type="button" class="pj-row-link" (click)="navigate.emit('vehicles/' + v.regNo)">{{ v.name }}</button><span class="pj-cell-sub">{{ v.regNo }}</span></td><td class="pj-num pj-col-md">{{ count(v.litres) }} litres</td><td class="pj-num" [title]="rupees(v.amount)">{{ whole(v.amount) }}</td><td class="pj-col-lg">{{ rate(v.meter, v.normal) }}</td><td>{{ rate(v.meter, v.perLitre) || 'Not known' }}</td>
            <td [class.uch-bad]="(v.offPercent ?? 0) > r.fuel.offBy">{{ v.offPercent == null ? '–' : offBy(v.offPercent) }}@if (v.odd) { <span class="pj-cell-sub">{{ plural(v.odd, 'fill') }} to look into</span> }</td></tr> }</tbody></table></div> }</section>
      <section class="uch-card" aria-labelledby="ir-d"><div class="uch-block-head"><h2 id="ir-d">Disposal</h2><p class="ptx-muted">{{ r.disposal.count ? plural(r.disposal.count, 'disposal') + ' brought ' + rupees(r.disposal.earned) + ' for things worth ' + rupees(r.disposal.worth) + ' in the books' : 'Nothing was disposed of in these months' }}</p></div>
        <pj-summary-list [rows]="gone()" /></section>
      @if (!off().length) { <p class="ptx-muted">Shelves, movements{{ r.finance.on ? ' and Finance' : '' }} agree on the quantity and value of every item.{{ r.finance.notLinked ? ' ' + plural(r.finance.notLinked, 'item') + ' in stock ' + (r.finance.notLinked === 1 ? 'is' : 'are') + ' not yet in Finance’s register.' : '' }}</p> }
      </div>
    } @else { <pj-skeleton shape="block" height="360px" /> }
  `,
})
export class InvReportComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  readonly frame = inject(FrameContextService);
  readonly months = monthOptions(0, -24);
  /** Empty until the server says which month the stores began in. */
  from = '';
  to = monthFrom(0);
  readonly d = signal<InvReport | null>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly rupees = rupees;
  readonly plural = plural;
  readonly qty = qty;
  readonly count = count;
  readonly rate = rateText;
  readonly offBy = (v: number) => offText(v).replace(/^a/, 'A');
  readonly date = dateText;
  readonly pc = percentText;
  readonly need = NEED_TEXT;
  readonly short = (v: number) => moneyShort(num(v));
  readonly whole = (v: number) => moneyWhole(num(v));
  readonly printed = dateText(new Date());
  readonly byMonth = computed<UchColumn[]>(() => this.d()!.months.map((m) => ({ label: m.text, name: m.text, note: this.short(m.worth), values: [Number(m.bought), Number(m.given)] })));
  readonly kinds = computed(() => this.bars(this.d()!.value.byKind));
  readonly places = computed(() => this.bars(this.d()!.value.byStore));
  readonly takers = computed(() => this.bars(this.d()!.value.byDepartment));
  readonly routes = computed(() => this.bars(this.d()!.buying.routes));
  /** What does not add up, in words. */
  readonly off = computed(() => {
    const { wrong, finance: f } = this.d()!;
    return [...wrong, ...f.differences.map((x) => `${x.name}: ${qty(x.here, x.unit)} worth ${rupees(x.valueHere)} here, ${qty(x.there, x.unit)} worth ${rupees(x.valueThere)} in Finance`)];
  });
  readonly deliveries = computed(() => {
    const b = this.d()!.buying;
    return [{ label: 'Deliveries inspected', value: String(b.deliveries) }, { label: 'Came on time', value: percentText(b.onTimePercent) }, { label: 'Penalty for late delivery', value: rupees(b.penalty) }, { label: 'Orders late today', value: String(b.lateNow) }];
  });
  readonly counted = computed(() => {
    const c = this.d()!.checks;
    return [{ label: 'Lines counted in these months', value: String(c.lines) }, { label: 'Agreed with the books', value: percentText(c.agreePercent) }, { label: 'Difference in value', value: rupees(c.difference) }, { label: 'Counts still open', value: c.late ? `${c.open}, ${c.late} late` : String(c.open) }];
  });
  readonly gone = computed(() => {
    const x = this.d()!.disposal;
    return [...x.ways.map((w) => ({ label: w.name, value: `${plural(w.count, 'disposal')}, ${rupees(w.earned)}` })), { label: 'Before the board', value: String(x.beforeBoard) }, { label: 'Approved, to be sold or sent', value: String(x.toSell) }, { label: 'Sold, still in the store', value: String(x.toLeave) }];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.problem.set('');
    this.api.get<InvReport>('/report', { fromMonth: this.from || undefined, toMonth: this.to }).subscribe({ next: (r) => { this.loading.set(false); this.from = r.from; this.d.set(r); }, error: (e) => { this.loading.set(false); this.problem.set(refusalText(e)); } });
  }

  private bars<T extends InvNamedValue>(rows: T[]): (T & { share: number })[] {
    const most = Math.max(...rows.map((x) => Number(x.value)), 1);
    return rows.map((x) => ({ ...x, share: Math.max(0, (Number(x.value) / most) * 100) }));
  }

  period(r: InvReport): string {
    const [a, b] = [r.months[0].text, r.months[r.months.length - 1].text];
    return a === b ? a : `${a} to ${b}`;
  }

  met(r: InvReport): string {
    const q = r.requests;
    return q.asked ? `${q.given} of ${q.asked} given, ${q.waiting} waiting` : 'Nothing was asked for';
  }

  speed(r: InvReport): string {
    const q = r.requests;
    if (!q.given) return q.asked ? 'None of them has been given yet' : 'Nothing was asked for in these months';
    return `Half were given ${q.days === 0 ? 'on the same day' : `within ${plural(q.days!, 'day')}`}. ${percentText(q.fullPercent)} of the lines were given in full${q.refused ? `, and ${plural(q.refused, 'request')} refused` : ''}`;
  }

  fuelled(r: InvReport): string {
    const f = r.fuel;
    if (!f.vehicles.length) return 'No fuel was given in these months';
    return `${count(Math.round(Number(f.litres)))} litres for ${this.whole(f.amount)}. ${Number(f.extraLitres) >= 1 ? `About ${count(Math.round(Number(f.extraLitres)))} litres more than normal use` : 'No more than normal use'}`;
  }

  without(x: InvReport['out']['items'][number]): string {
    const days = x.days === null ? 'Never in stock' : x.days ? `${plural(x.days, 'day')} without` : '';
    return x.outNow && x.days !== null ? (x.days ? `${days}, and none today` : 'None to give today') : days;
  }

  print(): void {
    printArea();
  }

  download(): void {
    const r = this.d()!;
    downloadCsv(`stores-report-${r.from.slice(0, 7)}-to-${r.to.slice(0, 7)}.csv`, reportRows(r), [{ key: 'part', label: 'Part' }, { key: 'name', label: 'Name' }, { key: 'measure', label: 'Measure' }, { key: 'value', label: 'Value' }]);
  }
}
