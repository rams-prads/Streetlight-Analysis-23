import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { UchMoney, UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { dateText, moneyShort, moneyWhole } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { downloadCsv, printArea } from '../../property-tax/ptx-utils';
import { UchChartComponent, UchColumn } from '../parts/uch-chart.component';
import { monthFrom, monthOptions, num, rupees } from '../uch-utils';

/** The report (UCH-FR-022): homes billed, money billed and received by month, source and ward, and what the inspectors found. */
@Component({
  selector: 'app-uch-report',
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
      <header class="uch-report-head"><b>{{ frame.cityName() }}</b><h1>User charges report</h1><p>{{ period(r) }}. Printed on {{ printed }}.</p></header>
      <div class="pj-figures uch-figures">
        <pj-figure label="Homes billed" [value]="pc(r.homes.percent)" [context]="r.homes.billed + ' of ' + r.homes.inPropertyTax + ' homes in Property Tax'" />
        <pj-figure label="Received of what was owed" [value]="pc(r.money.efficiency)" [context]="short(r.money.received) + ' received, ' + short(r.money.left) + ' left'" />
        <pj-figure label="Billed" [value]="short(r.money.billed)" [exact]="rupees(r.money.billed)" [context]="'After ' + whole(r.money.rebates) + ' taken off for days not collected'" />
        <pj-figure label="Fines" [value]="'' + r.fines.count" [context]="whole(r.fines.amount) + ' in all'" />
      </div>
      <section class="uch-card" aria-labelledby="rp-m">
        <div class="uch-block-head"><h2 id="rp-m">Waste charges month by month</h2><p class="ptx-muted">Under each month: the share of its bills that came in</p></div>
        <app-uch-chart [columns]="byMonth()" [series]="['Billed', 'Received']" about="Billed and received for each month" first="Month" noteHead="Share received" />
      </section>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="rp-s"><h2 id="rp-s">Money received, by source</h2>
          @if (sources().length) { <ul class="uch-bars">@for (s of sources(); track s.code) { <li><span>{{ s.name }}</span><b [title]="rupees(s.amount)">{{ whole(s.amount) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="s.share"></i></div></li> }</ul> } @else { <p class="ptx-muted">Nothing was received in these months.</p> }</section>
        <section class="uch-card" aria-labelledby="rp-f"><h2 id="rp-f">Fines, by offence</h2>
          @if (r.fines.kinds.length) { <ul class="uch-lines">@for (k of r.fines.kinds; track k.offence) { <li><div><b>{{ k.offence }}</b><small>{{ k.count }} {{ k.count === 1 ? 'fine' : 'fines' }}, {{ k.paid }} paid</small></div><span>{{ rupees(k.amount) }}</span></li> }</ul> } @else { <p class="ptx-muted">No fines in these months.</p> }</section>
      </div>
      <section class="uch-block" aria-labelledby="rp-w"><div class="uch-block-head"><h2 id="rp-w">Ward by ward</h2><p class="ptx-muted">The wards that paid least come first</p></div>
        <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num pj-col-md">Accounts</th><th scope="col" class="pj-num pj-col-md">Homes billed</th><th scope="col" class="pj-num pj-col-lg">Days not collected</th><th scope="col" class="pj-num">Billed</th><th scope="col" class="pj-num">Received</th><th scope="col">Share received</th></tr></thead>
          <tbody>@for (w of wards(); track w.wardNumber) { <tr><td>Ward {{ w.wardNumber }}<span class="pj-cell-sub">{{ w.wardName }}</span></td><td class="pj-num pj-col-md">{{ w.accounts }}</td><td class="pj-num pj-col-md">{{ w.billedHomes }}</td><td class="pj-num pj-col-lg">{{ w.missedDays }}</td><td class="pj-num" [title]="rupees(w.billed)">{{ whole(w.billed) }}</td><td class="pj-num" [title]="rupees(w.received)">{{ whole(w.received) }}</td><td><div class="ptx-bar-row"><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="cap(w.percent)"></i></div><span>{{ pc(w.percent) }}</span></div></td></tr> }</tbody></table></div></section>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="rp-b"><h2 id="rp-b">Big generators and places to stay</h2><pj-summary-list [rows]="bulk()" /></section>
        <section class="uch-card" aria-labelledby="rp-p"><h2 id="rp-p">Places, roads, parking and vending</h2><pj-summary-list [rows]="other()" /></section>
      </div>
      </div>
    } @else { <pj-skeleton shape="block" height="360px" /> }
  `,
})
export class UchReportComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  private api = inject(UchService);
  readonly frame = inject(FrameContextService);
  readonly months = monthOptions(0, -24);
  /** Empty until the server says which month has the first bills. */
  from = '';
  to = monthFrom(0);
  readonly d = signal<any>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly rupees = rupees;
  readonly pc = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${v}%`);
  readonly cap = (v: number | null) => Math.min(100, v || 0);
  readonly short = (v: UchMoney) => moneyShort(num(v));
  readonly whole = (v: UchMoney) => moneyWhole(num(v));
  readonly printed = dateText(new Date());
  readonly byMonth = computed<UchColumn[]>(() => (this.d()?.months || []).map((m: any) => ({ label: m.text, name: m.text, note: this.pc(m.percent), values: [Number(m.billed), Number(m.received)] })));
  /** The ones to look at first: the smallest share received. A ward with nothing billed has no share and goes last. */
  readonly wards = computed(() => [...(this.d()?.wards || [])].sort((a: any, b: any) => (a.percent ?? 1e9) - (b.percent ?? 1e9) || a.wardNumber - b.wardNumber));
  readonly sources = computed(() => {
    const rows = (this.d()?.bySource || []).filter((s: any) => Number(s.amount) > 0).sort((a: any, b: any) => Number(b.amount) - Number(a.amount)), most = Number(rows[0]?.amount || 1);
    return rows.map((s: any) => ({ ...s, share: (Number(s.amount) / most) * 100 }));
  });
  readonly bulk = computed(() => {
    const { bulk: b, stay: s } = this.d();
    return [['To register', b.found], ['Registered', b.registered], ['Passed the last check', b.comply], ['Failed the last check', b.fail], ['Not checked yet', b.notChecked], ['Treat their own waste', b.processing], ['Waste they make a day', `${Number(b.kgPerDay).toLocaleString('en-IN')} kg`],
      ['Places to stay billed', `${s.billed} of ${s.accounts}`], ['Whose rooms or beds differ', s.differences]].map(([label, value]) => ({ label: String(label), value: String(value) }));
  });
  readonly other = computed(() => {
    const { bookings: b, parking: p, events: e, vending: v } = this.d();
    return [...(b.places || []).map((x: any) => ({ label: x.name, value: `${x.count} ${x.count === 1 ? 'booking' : 'bookings'}, ${x.guests} people` })), { label: 'Road permits asked for', value: `${e.asked}, ${e.permitted} given` }, ...(p ? [{ label: 'Bays taken now', value: `${p.taken} of ${p.bays}` }, { label: 'Received from parking', value: this.whole(p.received) }] : []),
      { label: 'Street vending charged', value: this.whole(v.charged) }, { label: 'Street vending received', value: this.whole(v.received) }];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.problem.set('');
    this.api.get<any>('/report', { fromMonth: this.from || undefined, toMonth: this.to }).subscribe({ next: (r) => { this.loading.set(false); this.from = r.from; this.d.set(r); }, error: (e) => { this.loading.set(false); this.problem.set(refusalText(e)); } });
  }

  period(r: any): string {
    const [a, b] = [r.months[0].text, r.months[r.months.length - 1].text];
    return a === b ? a : `${a} to ${b}`;
  }

  print(): void {
    printArea();
  }

  download(): void {
    downloadCsv(`user-charges-wards-${this.from.slice(0, 7)}-to-${this.to.slice(0, 7)}.csv`, this.wards(), [{ key: 'wardNumber', label: 'Ward' }, { key: 'wardName', label: 'Name' }, { key: 'accounts', label: 'Accounts' }, { key: 'billedHomes', label: 'Homes billed' }, { key: 'missedDays', label: 'Days not collected' }, { key: 'billed', label: 'Billed' }, { key: 'received', label: 'Received' }, { key: 'percent', label: 'Share received (%)' }]);
  }
}
