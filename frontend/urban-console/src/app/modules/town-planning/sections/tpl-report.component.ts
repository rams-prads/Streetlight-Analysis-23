import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TplMoney, TplOptions } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { dateText, moneyShort, moneyWhole, plural } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { downloadCsv, printArea } from '../../property-tax/ptx-utils';
import { UchChartComponent, UchColumn } from '../../user-charges/parts/uch-chart.component';
import { monthFrom, monthOptions } from '../../user-charges/uch-utils';
import { num, rupees, sqMetres } from '../tpl-utils';

export interface TplReportKind {
  kind: string; kindText: string; group: string; received: number; finished: number; given: number; notGiven: number; days: number | null; open: number; late: number; withApplicant: number;
  steps: { code: string; text: string; count: number; late: number }[]; money: TplMoney;
}
interface Ward { wardNumber: number; wardName: string; received: number; finished: number; open: number; late: number; violations: number; money: TplMoney }
export interface TplReport {
  from: string; to: string;
  months: { month: string; text: string; received: number; finished: number; found: number; settled: number; money: TplMoney; adverts: TplMoney }[];
  totals: { received: number; finished: number; given: number; notGiven: number; open: number; late: number; withApplicant: number; days: number | null; money: TplMoney };
  kinds: TplReportKind[];
  enforcement: { notices: number; drives: number; goodsKept: number; ends: { text: string; count: number }[]; kinds: TplReportKind[] };
  layouts: { approved: number; works: number; final: number; plots: number; held: number; released: number; openSqm: number; givenSqm: number };
  tdr: { issuedSqm: number; usedSqm: number; soldSqm: number; leftSqm: number; certificates: number };
  roads: { going: number; done: number; plotsGiven: number; givenSqm: number; plotsLeft: number };
  adverts: { live: number; endSoon: number; ranOut: number; unpermitted: number; received: TplMoney };
  money: { code: string; text: string; amount: TplMoney }[];
  wards: Ward[];
}

const days = (n: number | null) => (n === null ? '–' : plural(n, 'day', 'days'));
/** Where the open ones of a kind stand: "Works on site: 2, Draft approval: 1". The late ones are named first. */
export function standText(k: Pick<TplReportKind, 'steps'>): string {
  return [...k.steps].sort((a, b) => b.late - a.late || b.count - a.count).map((s) => `${s.text}: ${s.count}${s.late ? ` (${s.late} late)` : ''}`).join(', ');
}
/** The largest amounts, each with its share of the largest; what is left is one line. */
export function moneyBars(rows: { text: string; amount: TplMoney }[], most = 7): { name: string; amount: number; share: number }[] {
  const all = rows.map((r) => ({ name: r.text, amount: num(r.amount) || 0 })).filter((r) => r.amount > 0).sort((a, b) => b.amount - a.amount);
  const shown = all.length > most + 1 ? [...all.slice(0, most), { name: `${all.length - most} smaller heads`, amount: all.slice(most).reduce((s, r) => s + r.amount, 0) }] : all;
  const top = Math.max(1, ...shown.map((r) => r.amount));
  return shown.map((r) => ({ ...r, share: (r.amount / top) * 100 }));
}

/** The report (SRS TPL-FR-022): applications by kind, step and deadline, enforcement, layouts, road land, development rights, hoardings and the money, for the months chosen. */
@Component({
  selector: 'app-tpl-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule, UchChartComponent],
  template: `
    <form class="ptx-register-bar uch-period no-print" (submit)="$event.preventDefault(); load()">
      <pj-field label="From"><select class="pj-input" name="from" [(ngModel)]="from">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <pj-field label="To"><select class="pj-input" name="to" [(ngModel)]="to">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="loading() || from > to" [attr.aria-busy]="loading()">Show</button>
      @if (d()) { <span class="uch-period-out"><button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download the wards</button><button type="button" class="pj-btn pj-btn-secondary" (click)="print()" title="Print the report, or save it as a PDF">Print the report</button></span> }
    </form>
    @if (problem()) { <pj-error-state heading="We could not work out the report" [todo]="problem()" (retry)="load()" /> }
    @else if (d(); as r) {
      <div class="uch-report ptx-print-area" [attr.aria-busy]="loading()">
        <header class="uch-report-head"><b>{{ frame.cityName() }}</b><h1>Town planning report</h1><p>{{ period(r) }}. Printed on {{ printed }}.</p></header>
        <div class="pj-figures uch-figures">
          <pj-figure label="Applications finished" [value]="'' + r.totals.finished" [context]="r.totals.received + ' came in, ' + r.totals.notGiven + ' refused or withdrawn'" />
          <pj-figure label="Time to finish one" [value]="days(r.totals.days)" context="On average, from asking to the paper" />
          <pj-figure label="Applications late today" [value]="'' + r.totals.late" [context]="'Of ' + r.totals.open + ' open; ' + r.totals.withApplicant + ' wait for the applicant'" />
          <pj-figure label="Money received" [value]="short(r.totals.money)" [exact]="rupees(r.totals.money)" [context]="'Of it ' + short(r.adverts.received) + ' from hoardings'" />
        </div>
        <section class="uch-card" aria-labelledby="tr-m"><h2 id="tr-m">Applications month by month</h2>
          <app-uch-chart [columns]="byMonth()" [series]="['Came in', 'Finished']" [plain]="true" about="Applications that came in and were finished each month" first="Month" /></section>
        <section class="uch-block" aria-labelledby="tr-k"><div class="uch-block-head"><h2 id="tr-k">Each kind of application</h2><p class="ptx-muted">Open and late are as of today</p></div>
          <div class="pj-table-wrap"><table class="pj-table tpl-kinds-table"><thead><tr><th scope="col">Asked for</th><th scope="col" class="pj-num">Came in</th><th scope="col" class="pj-num">Finished</th><th scope="col" class="pj-num pj-col-md">Days taken</th><th scope="col" class="pj-num">Open</th><th scope="col" class="pj-num">Late</th><th scope="col" class="pj-col-md">Where the open ones are</th><th scope="col" class="pj-num pj-col-lg">Received</th></tr></thead>
            <tbody>@for (k of r.kinds; track k.kind) { <tr><td>{{ k.kindText }}</td><td class="pj-num">{{ k.received }}</td><td class="pj-num">{{ k.finished }}@if (k.notGiven) { <span class="pj-cell-sub">{{ k.notGiven }} not given</span> }</td><td class="pj-num pj-col-md">{{ k.days ?? '–' }}</td><td class="pj-num">{{ k.open }}</td><td class="pj-num" [class.tpl-late]="k.late">{{ k.late }}</td><td class="pj-col-md tpl-where">{{ stand(k) || 'None open' }}</td><td class="pj-num pj-col-lg" [title]="rupees(k.money)">{{ whole(k.money) }}</td></tr> }</tbody></table></div></section>
        <div class="pj-cols even">
          <section class="uch-card" aria-labelledby="tr-e"><h2 id="tr-e">Enforcement</h2>
            <ul class="uch-lines">@for (k of r.enforcement.kinds; track k.kind) { <li><div><b>{{ k.kindText }}</b><small [class.uch-bad]="k.late">{{ k.received }} found, {{ k.finished }} settled{{ k.days === null ? '' : ' in about ' + days(k.days) }}{{ k.late ? ', ' + k.late + ' late' : '' }}</small></div><span>{{ k.open }} open</span></li> }</ul>
            <pj-summary-list [rows]="force()" /></section>
          <section class="uch-card" aria-labelledby="tr-p"><h2 id="tr-p">Money received, by what it was for</h2>
            @if (bars().length) { <ul class="uch-bars">@for (s of bars(); track s.name) { <li><span>{{ s.name }}</span><b [title]="rupees(s.amount)">{{ whole(s.amount) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="s.share"></i></div></li> }</ul> } @else { <p class="ptx-muted">Nothing was received in these months.</p> }</section>
        </div>
        <div class="pj-cols even">
          <section class="uch-card" aria-labelledby="tr-l"><h2 id="tr-l">Layouts, all to date</h2><pj-summary-list [rows]="layouts()" /></section>
          <section class="uch-card" aria-labelledby="tr-t"><h2 id="tr-t">Road land and development rights, all to date</h2>
            <div class="tpl-right-left"><p>{{ sq(r.tdr.leftSqm) }} of the {{ sq(r.tdr.issuedSqm) }} of rights given can still be used</p><span class="tpl-right-bar" aria-hidden="true"><i [style.width.%]="r.tdr.issuedSqm ? (r.tdr.leftSqm / r.tdr.issuedSqm) * 100 : 0"></i></span></div>
            <pj-summary-list [rows]="rights()" /></section>
        </div>
        <section class="uch-card" aria-labelledby="tr-h"><h2 id="tr-h">Hoardings today</h2>
          <ul class="tpl-count-row">@for (h of hoardings(); track h.text) { <li [class.bad]="h.bad && h.count"><b>{{ h.count }}</b><span>{{ h.text }}</span></li> }</ul></section>
        <section class="uch-block" aria-labelledby="tr-w"><div class="uch-block-head"><h2 id="tr-w">Ward by ward</h2><p class="ptx-muted">Wards with late applications come first</p></div>
          <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num">Came in</th><th scope="col" class="pj-num">Finished</th><th scope="col" class="pj-num">Open</th><th scope="col" class="pj-num">Late</th><th scope="col" class="pj-num pj-col-md">Enforcement cases found</th><th scope="col" class="pj-num">Received</th></tr></thead>
            <tbody>@for (w of wards(); track w.wardNumber) { <tr><td>{{ w.wardNumber ? 'Ward ' + w.wardNumber + ', ' + w.wardName : 'No ward' }}</td><td class="pj-num">{{ w.received }}</td><td class="pj-num">{{ w.finished }}</td><td class="pj-num">{{ w.open }}</td><td class="pj-num" [class.tpl-late]="w.late">{{ w.late }}</td><td class="pj-num pj-col-md">{{ w.violations }}</td><td class="pj-num" [title]="rupees(w.money)">{{ whole(w.money) }}</td></tr> }</tbody></table></div></section>
      </div>
    } @else { <pj-skeleton shape="block" height="360px" /> }
  `,
})
export class TplReportComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  private api = inject(TplService);
  readonly frame = inject(FrameContextService);
  readonly months = monthOptions(0, -24);
  /** Empty until the server says which month has the first applications. */
  from = '';
  to = monthFrom(0);
  readonly d = signal<TplReport | null>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly rupees = rupees;
  readonly days = days;
  readonly sq = (v: number) => sqMetres(v);
  readonly stand = standText;
  readonly short = (v: TplMoney) => moneyShort(num(v));
  readonly whole = (v: TplMoney) => moneyWhole(num(v));
  readonly printed = dateText(new Date());
  readonly byMonth = computed<UchColumn[]>(() => (this.d()?.months || []).map((m) => ({ label: m.text, name: m.text, values: [m.received, m.finished] })));
  readonly wards = computed(() => [...(this.d()?.wards || [])].sort((a, b) => b.late - a.late || a.wardNumber - b.wardNumber));
  readonly bars = computed(() => moneyBars(this.d()?.money || []));
  readonly force = computed<PjSummaryRow[]>(() => {
    const e = this.d()!.enforcement;
    return [{ label: 'Notices sent', value: `${e.notices}` }, { label: 'Removal drives done', value: `${e.drives}` }, { label: 'Goods still kept', value: `${e.goodsKept}` }, ...e.ends.map((x) => ({ label: `Ended: ${x.text.charAt(0).toLowerCase()}${x.text.slice(1)}`, value: `${x.count}` }))];
  });
  readonly layouts = computed<PjSummaryRow[]>(() => {
    const l = this.d()!.layouts;
    return [['Approved', l.approved], ['With works going on', l.works], ['Finally approved', l.final], ['Plots in them', l.plots], ['Plots still held as security', l.held], ['Plots given back to the owners', l.released], ['Parks and open space', this.sq(l.openSqm)], ['Of it handed to the city', this.sq(l.givenSqm)]].map(([label, value]) => ({ label: `${label}`, value: `${value}` }));
  });
  readonly rights = computed<PjSummaryRow[]>(() => {
    const { tdr: t, roads: r } = this.d()!;
    return [['Certificates given', t.certificates], ['Rights sold to others', this.sq(t.soldSqm)], ['Rights used on buildings and charges', this.sq(t.usedSqm)], ['Roads being widened', r.going], ['Roads widened', r.done], ['Plots that gave their land', r.plotsGiven], ['Land given for roads', this.sq(r.givenSqm)], ['Plots still to give', r.plotsLeft]].map(([label, value]) => ({ label: `${label}`, value: `${value}` }));
  });
  readonly hoardings = computed(() => {
    const a = this.d()!.adverts;
    return [{ count: a.live, text: 'with a permission' }, { count: a.endSoon, text: 'of them end within a month' }, { count: a.ranOut, text: 'up after the permission ran out', bad: true }, { count: a.unpermitted, text: 'put up without permission', bad: true }];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.problem.set('');
    this.api.get<TplReport>('/report', { fromMonth: this.from || undefined, toMonth: this.to }).subscribe({ next: (r) => { this.loading.set(false); this.from = r.from; this.d.set(r); }, error: (e) => { this.loading.set(false); this.problem.set(refusalText(e)); } });
  }

  period(r: TplReport): string {
    const [a, b] = [r.months[0].text, r.months[r.months.length - 1].text];
    return a === b ? a : `${a} to ${b}`;
  }

  print(): void {
    printArea();
  }

  download(): void {
    downloadCsv(`town-planning-wards-${this.from.slice(0, 7)}-to-${this.to.slice(0, 7)}.csv`, this.wards(), [{ key: 'wardNumber', label: 'Ward' }, { key: 'wardName', label: 'Name' }, { key: 'received', label: 'Came in' }, { key: 'finished', label: 'Finished' }, { key: 'open', label: 'Open' }, { key: 'late', label: 'Late' }, { key: 'violations', label: 'Enforcement cases found' }, { key: 'money', label: 'Received' }]);
  }
}
