import { Component, OnInit, computed, inject, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { BpmService } from '../../../core/services/bpm.service';
import { dateText, moneyExact, moneyShort, moneyWhole, plural } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { downloadCsv, printArea } from '../../property-tax/ptx-utils';
import { UchChartComponent, UchColumn } from '../../user-charges/parts/uch-chart.component';
import { isoDay, monthFrom, monthOptions } from '../../user-charges/uch-utils';
import { dayText, errorText, sqm } from '../bpm-utils';

interface Kind { code: string; en: string; received: number; permits: number; deemed: number; refused: number; certificates: number; open: number; building: number; avgDays: number | null }
interface Agency { authority: string; asked: number; answered: number; deemed: number; refused: number; waiting: number; late: number; longest: number; avgDays: number | null; inTimePct: number | null }
interface Report {
  from: string; to: string; limitDays: number; kinds: Kind[]; agencies: Agency[]; collected: { own: number; cess: number; held: number; heads: { code: string; en: string; amount: number }[]; months: { month: string; amount: number }[] };
  deviations: { stage: string; en: string; at: string; approvedSqm: number; measuredSqm: number; deviationPct: number; ok: boolean; remark: string | null; penalty: number; appNo: string; projectName: string }[]; deviationsTotal: number; changes: { REVISE: number; EXTEND: number; TRANSFER: number };
}

/** The last day of the month a first day belongs to, but never later than today. */
export function monthEnd(first: string, now = new Date()): string {
  const [y, m] = first.split('-').map(Number), end = new Date(y, m, 0);
  return isoDay(end > now ? now : end);
}

/** A column for every month of the period, also for one in which nothing came in. */
export function everyMonth(from: string, to: string, got: { month: string; amount: number }[]): UchColumn[] {
  const [y, m] = from.split('-').map(Number), out: UchColumn[] = [];
  for (let t = new Date(y, m - 1, 1); isoDay(t) <= to.slice(0, 10); t = new Date(t.getFullYear(), t.getMonth() + 1, 1))
    out.push({ label: t.toLocaleDateString('en-IN', { month: 'short' }), name: t.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }), values: [Number(got.find((g) => g.month === isoDay(t).slice(0, 7))?.amount || 0)] });
  return out;
}

/** The report on building permissions: how many and how fast by kind of building, how long each department takes, what was collected, and who built more than the plan. */
@Component({
  selector: 'app-bpm-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule, UchChartComponent],
  template: `
    <form class="bpm-period no-print" (submit)="$event.preventDefault(); load()">
      <pj-field label="From"><select class="pj-input" name="from" [(ngModel)]="from">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <pj-field label="To"><select class="pj-input" name="to" [(ngModel)]="to">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="loading() || from > to" [attr.aria-busy]="loading()">Show</button>
      @if (d()) { <span class="bpm-period-out"><button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download</button><button type="button" class="pj-btn pj-btn-secondary" (click)="print()" title="Print the report, or save it as a PDF">Print</button></span> }
    </form>
    @if (problem()) { <pj-error-state heading="We could not work out the report" [todo]="problem()" (retry)="load()" /> }
    @else if (d(); as r) {
      <div class="bpm-report ptx-print-area" [attr.aria-busy]="loading()">
        <header class="bpm-report-head"><b>{{ frame.cityName() }}</b><h1>Building permissions report</h1><p>{{ day(r.from) }} to {{ day(r.to) }}. Printed on {{ printed }}.</p></header>
        <div class="pj-figures">
          <pj-figure label="Permits given" [value]="'' + sum('permits')" [context]="sum('deemed') ? sum('deemed') + ' of them by law, not decided in time' : 'None went by law'" />
          <pj-figure label="Time to a permit" [value]="speed() === null ? '–' : plural(round(speed()!), 'day')" [context]="'Single window, from paying to the permit. The limit is ' + r.limitDays" />
          <pj-figure label="Kept by the city" [value]="short(r.collected.own)" [exact]="rupees(r.collected.own)" [context]="'And ' + short(r.collected.cess) + ' of labour cess for the welfare board'" />
          <pj-figure label="Occupancy certificates" [value]="'' + sum('certificates')" [context]="plural(sum('building'), 'building') + ' under construction today'" />
        </div>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="br-k"><div class="ptx-section-head"><h2 id="br-k">Each kind of building</h2><p class="ptx-muted">Open and being built are as of today</p></div>
          <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Kind</th><th scope="col" class="pj-num">Applied</th><th scope="col" class="pj-num">Permits</th><th scope="col" class="pj-num">Refused</th><th scope="col" class="pj-num">Days taken</th><th scope="col" class="pj-num">Certificates</th><th scope="col" class="pj-num">Open</th><th scope="col" class="pj-num">Being built</th></tr></thead>
            <tbody>@for (k of r.kinds; track k.code) { <tr><td>{{ k.en }}</td><td class="pj-num">{{ k.received }}</td><td class="pj-num">{{ k.permits }}@if (k.deemed) { <span class="pj-cell-sub bpm-late">{{ k.deemed }} by law</span> }</td><td class="pj-num">{{ k.refused }}</td><td class="pj-num" [class.bpm-late]="(k.avgDays ?? 0) > r.limitDays">{{ k.avgDays === null ? '–' : round(k.avgDays) }}</td><td class="pj-num">{{ k.certificates }}</td><td class="pj-num">{{ k.open }}</td><td class="pj-num">{{ k.building }}</td></tr> } @empty { <tr><td colspan="8">Nobody applied in these months.</td></tr> }</tbody></table></div></section>
        <div class="fnc-grid">
          <section class="ptx-home-panel fnc-panel" aria-labelledby="br-m"><div class="ptx-section-head"><h2 id="br-m">Money received each month</h2></div>
            @if (byMonth().length) { <app-uch-chart [columns]="byMonth()" [series]="['Received']" about="Money received each month, with the labour cess" first="Month" /> } @else { <p class="ptx-muted">Nothing was received in these months.</p> }</section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="br-h"><div class="ptx-section-head"><h2 id="br-h">What it was for</h2></div>
            @if (r.collected.heads.length) { <ul class="bpm-heads">@for (h of heads(); track h.code) { <li><span>{{ h.en }}</span><b [title]="rupees(h.amount)">{{ whole(h.amount) }}</b><span class="bpm-share" aria-hidden="true"><i [style.width.%]="h.share"></i></span></li> }</ul> } @else { <p class="ptx-muted">Nothing was received in these months.</p> }
            @if (r.collected.held) { <p class="bpm-small">{{ rupees(r.collected.held) }} more is held as deposits and goes back to the owners.</p> }</section>
        </div>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="br-a"><div class="ptx-section-head"><h2 id="br-a">How long each department takes</h2><p class="ptx-muted">Departments with late answers come first</p></div>
          <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Department</th><th scope="col" class="pj-num">Asked</th><th scope="col" class="pj-num">Answered</th><th scope="col" class="pj-num">Taken as given</th><th scope="col" class="pj-num">Days taken</th><th scope="col" class="pj-num">In time</th><th scope="col" class="pj-num">Waiting</th><th scope="col" class="pj-num">Longest delay</th></tr></thead>
            <tbody>@for (g of r.agencies; track g.authority) { <tr><td>{{ g.authority }}</td><td class="pj-num">{{ g.asked }}</td><td class="pj-num">{{ g.answered }}@if (g.refused) { <span class="pj-cell-sub">{{ g.refused }} refused</span> }</td><td class="pj-num">{{ g.deemed }}</td><td class="pj-num">{{ g.avgDays === null ? '–' : round(g.avgDays) }}</td><td class="pj-num">{{ g.inTimePct === null ? '–' : round(g.inTimePct) + '%' }}</td><td class="pj-num">{{ g.waiting }}@if (g.late) { <span class="pj-cell-sub bpm-late">{{ g.late }} late</span> }</td><td class="pj-num" [class.bpm-late]="g.longest > 0">{{ g.longest ? plural(g.longest, 'day') : '–' }}</td></tr> } @empty { <tr><td colspan="8">No department was asked in these months.</td></tr> }</tbody></table></div></section>
        <div class="fnc-grid">
          <section class="ptx-home-panel fnc-panel" aria-labelledby="br-d"><div class="ptx-section-head"><h2 id="br-d">Built more than the plan</h2></div>
            <ul class="bpm-list">@for (v of r.deviations; track v.appNo + v.stage) { <li><div class="bpm-line"><button type="button" class="pj-row-link" (click)="navigate.emit('application/' + v.appNo)">{{ v.projectName }}</button><b class="bpm-late">+{{ v.deviationPct }}%</b></div><small>{{ v.en }}, {{ day(v.at) }}: {{ size(v.measuredSqm) }} against {{ size(v.approvedSqm) }}. {{ v.penalty ? rupees(v.penalty) + ' charged' : 'Within what is tolerated' }}</small></li> } @empty { <li>Every building measured in these months matches its plan.</li> }</ul>
            @if (r.deviationsTotal > r.deviations.length) { <p class="bpm-small">And {{ r.deviationsTotal - r.deviations.length }} more.</p> }</section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="br-c"><div class="ptx-section-head"><h2 id="br-c">Changes to permits</h2></div>
            <pj-summary-list [rows]="[{ label: 'Revised plans', value: '' + r.changes.REVISE }, { label: 'More time given', value: '' + r.changes.EXTEND }, { label: 'New owners', value: '' + r.changes.TRANSFER }]" /></section>
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="360px" /> }
  `,
})
export class BpmReportComponent implements OnInit {
  readonly navigate = output<string>();
  private bpm = inject(BpmService);
  readonly frame = inject(FrameContextService);
  readonly months = monthOptions(0, -24);
  /** Starts with the financial year. */
  from = monthFrom(-((new Date().getMonth() + 9) % 12));
  to = monthFrom(0);
  readonly d = signal<Report | null>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly rupees = moneyExact;
  readonly short = moneyShort;
  readonly whole = moneyWhole;
  readonly day = dayText;
  readonly size = sqm;
  readonly plural = plural;
  readonly round = (n: number) => Math.max(n > 0 ? 1 : 0, Math.round(n));
  readonly printed = dateText(new Date());
  readonly sum = (k: 'permits' | 'deemed' | 'certificates' | 'building') => (this.d()?.kinds || []).reduce((n, x) => n + x[k], 0);
  /** Days to a permit over every kind, each weighed by how many permits it had. */
  readonly speed = computed(() => {
    const k = (this.d()?.kinds || []).filter((x) => x.avgDays !== null && x.permits), n = k.reduce((s, x) => s + x.permits, 0);
    return n ? k.reduce((s, x) => s + x.avgDays! * x.permits, 0) / n : null;
  });
  readonly byMonth = computed<UchColumn[]>(() => (this.d() && this.d()!.collected.months.length ? everyMonth(this.d()!.from, this.d()!.to, this.d()!.collected.months) : []));
  readonly heads = computed(() => {
    const h = [...(this.d()?.collected.heads || [])].sort((a, b) => b.amount - a.amount), top = Math.max(1, h[0]?.amount || 0);
    return h.map((x) => ({ ...x, share: (x.amount / top) * 100 }));
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.problem.set('');
    this.bpm.get<Report>('/report', { from: this.from, to: monthEnd(this.to) }).subscribe({ next: (r) => { this.loading.set(false); this.d.set(r); }, error: (e) => { this.loading.set(false); this.problem.set(errorText(e)); } });
  }

  print(): void {
    printArea();
  }

  download(): void {
    downloadCsv(`building-permissions-${this.from.slice(0, 7)}-to-${this.to.slice(0, 7)}.csv`, this.d()!.kinds, [{ key: 'en', label: 'Kind of building' }, { key: 'received', label: 'Applied' }, { key: 'permits', label: 'Permits' }, { key: 'deemed', label: 'Of them by law' }, { key: 'refused', label: 'Refused' },
      { key: 'avgDays', label: 'Days taken' }, { key: 'certificates', label: 'Occupancy certificates' }, { key: 'open', label: 'Open today' }, { key: 'building', label: 'Being built today' }]);
  }
}
