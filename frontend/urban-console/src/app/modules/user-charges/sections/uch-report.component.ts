import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { UchMoney, UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { downloadCsv } from '../../water/water-utils';
import { monthFrom, monthOptions, num, rupees, rupeesShort } from '../uch-utils';

/** The first month of the financial year that has today in it, counted from this month. */
const yearStart = () => -((new Date().getMonth() + 9) % 12);

/** The report (UCH-FR-022): homes billed, money billed and received by month, source and ward, and what the inspectors found. */
@Component({
  selector: 'app-uch-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <form class="ptx-register-bar uch-period" (submit)="$event.preventDefault(); load()">
      <pj-field label="From"><select class="pj-input" name="from" [(ngModel)]="from">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <pj-field label="To"><select class="pj-input" name="to" [(ngModel)]="to">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="loading() || from > to" [attr.aria-busy]="loading()">Show</button>
      @if (d()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download the wards</button> }
    </form>
    @if (problem()) { <pj-error-state heading="We could not work out the report" [todo]="problem()" (retry)="load()" /> }
    @else if (d(); as r) {
      <div class="pj-figures uch-figures">
        <pj-figure label="Homes billed" [value]="pc(r.homes.percent)" [context]="r.homes.billed + ' of ' + r.homes.inPropertyTax + ' homes in Property Tax'" />
        <pj-figure label="Received of what was owed" [value]="pc(r.money.efficiency)" [context]="rupees(r.money.received) + ' received, ' + rupees(r.money.left) + ' left'" />
        <pj-figure label="Billed" [value]="short(r.money.billed)" [exact]="rupees(r.money.billed)" [context]="'After ' + rupees(r.money.rebates) + ' taken off for days not collected'" />
        <pj-figure label="Fines" [value]="'' + r.fines.count" [context]="rupees(r.fines.amount)" />
      </div>
      <section class="uch-card" aria-labelledby="rp-m">
        <div class="uch-block-head"><h2 id="rp-m">Waste charges month by month</h2><ul class="uch-legend"><li><i class="a"></i>Billed</li><li><i class="b"></i>Received</li></ul></div>
        <div class="uch-chart" role="img" [attr.aria-label]="chartText(r)">
          @for (m of r.months; track m.month) { <div class="uch-chart-col" [attr.title]="m.text + ': billed ' + rupees(m.billed) + ', received ' + rupees(m.received)"><div class="uch-chart-bars"><i class="a" [style.height.%]="high(m.billed)"></i><i class="b" [style.height.%]="high(m.received)"></i></div><span>{{ m.text.slice(0, 3) }}</span></div> }
        </div>
        <details><summary>The same as a table</summary><div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Month</th><th scope="col" class="pj-num">Billed</th><th scope="col" class="pj-num">Received</th></tr></thead><tbody>@for (m of r.months; track m.month) { <tr><td>{{ m.text }}</td><td class="pj-num">{{ rupees(m.billed) }}</td><td class="pj-num">{{ rupees(m.received) }}</td></tr> }</tbody></table></div></details>
      </section>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="rp-s"><h2 id="rp-s">Money received, by source</h2>
          @if (sources().length) { <ul class="uch-bars">@for (s of sources(); track s.code) { <li><span>{{ s.name }}</span><b>{{ rupees(s.amount) }}</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="s.share"></i></div></li> }</ul> } @else { <p class="ptx-muted">Nothing was received in these months.</p> }</section>
        <section class="uch-card" aria-labelledby="rp-f"><h2 id="rp-f">Fines, by offence</h2>
          @if (r.fines.kinds.length) { <ul class="uch-lines">@for (k of r.fines.kinds; track k.offence) { <li><div><b>{{ k.offence }}</b><small>{{ k.count }} {{ k.count === 1 ? 'fine' : 'fines' }}, {{ k.paid }} paid</small></div><span>{{ rupees(k.amount) }}</span></li> }</ul> } @else { <p class="ptx-muted">No fines in these months.</p> }</section>
      </div>
      <section class="uch-block" aria-labelledby="rp-w"><h2 id="rp-w">Ward by ward</h2>
        <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num pj-col-md">Accounts</th><th scope="col" class="pj-num pj-col-md">Homes billed</th><th scope="col" class="pj-num pj-col-lg">Days not collected</th><th scope="col" class="pj-num">Billed</th><th scope="col" class="pj-num">Received</th><th scope="col">Share received</th></tr></thead>
          <tbody>@for (w of r.wards; track w.wardNumber) { <tr><td>Ward {{ w.wardNumber }}<span class="pj-cell-sub">{{ w.wardName }}</span></td><td class="pj-num pj-col-md">{{ w.accounts }}</td><td class="pj-num pj-col-md">{{ w.billedHomes }}</td><td class="pj-num pj-col-lg">{{ w.missedDays }}</td><td class="pj-num">{{ rupees(w.billed) }}</td><td class="pj-num">{{ rupees(w.received) }}</td><td><div class="ptx-bar-row"><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="cap(w.percent)"></i></div><span>{{ pc(w.percent) }}</span></div></td></tr> }</tbody></table></div></section>
      <div class="pj-cols even">
        <section class="uch-card" aria-labelledby="rp-b"><h2 id="rp-b">Big generators and places to stay</h2><pj-summary-list [rows]="bulk()" /></section>
        <section class="uch-card" aria-labelledby="rp-p"><h2 id="rp-p">Places, roads, parking and vending</h2><pj-summary-list [rows]="other()" /></section>
      </div>
    } @else { <pj-skeleton shape="block" height="360px" /> }
  `,
})
export class UchReportComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  private api = inject(UchService);
  readonly months = monthOptions(0, -24);
  from = monthFrom(yearStart());
  to = monthFrom(0);
  readonly d = signal<any>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly rupees = rupees;
  readonly pc = (v: number | null | undefined) => (v === null || v === undefined ? '–' : `${v}%`);
  readonly cap = (v: number | null) => Math.min(100, v || 0);
  readonly short = (v: UchMoney) => ((num(v) || 0) < 100000 ? rupees(v) : rupeesShort(v));
  private readonly top = computed(() => Math.max(1, ...(this.d()?.months || []).flatMap((m: any) => [Number(m.billed), Number(m.received)])));
  readonly sources = computed(() => {
    const rows = (this.d()?.bySource || []).filter((s: any) => Number(s.amount) > 0).sort((a: any, b: any) => Number(b.amount) - Number(a.amount)), most = Number(rows[0]?.amount || 1);
    return rows.map((s: any) => ({ ...s, share: (Number(s.amount) / most) * 100 }));
  });
  readonly bulk = computed(() => {
    const { bulk: b, stay: s } = this.d();
    return [['To register', b.found], ['Registered', b.registered], ['Passed the last check', b.comply], ['Failed the last check', b.fail], ['Not checked yet', b.notChecked], ['Treat their own waste', b.processing], ['Waste they make a day', `${Number(b.kgPerDay).toLocaleString('en-IN')} kg`],
      ['Places to stay billed', `${s.accounts}, ${rupees(s.billed)}`], ['Whose rooms or beds differ', s.differences]].map(([label, value]) => ({ label: String(label), value: String(value) }));
  });
  readonly other = computed(() => {
    const { bookings: b, parking: p, events: e, vending: v } = this.d();
    return [...(b.places || []).map((x: any) => ({ label: x.name, value: `${x.count} ${x.count === 1 ? 'booking' : 'bookings'}, ${x.guests} people` })), { label: 'Road permits asked for', value: `${e.asked}, ${e.permitted} given` }, ...(p ? [{ label: 'Bays taken now', value: `${p.taken} of ${p.bays}` }, { label: 'Received from parking', value: rupees(p.received) }] : []),
      { label: 'Street vending charged', value: rupees(v.charged) }, { label: 'Street vending received', value: rupees(v.received) }];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.problem.set('');
    this.api.get('/report', { fromMonth: this.from, toMonth: this.to }).subscribe({ next: (r) => { this.loading.set(false); this.d.set(r); }, error: (e) => { this.loading.set(false); this.problem.set(refusalText(e)); } });
  }

  high(v: UchMoney): number {
    return (Number(v) / this.top()) * 100;
  }

  chartText(r: any): string {
    return `Billed and received for each month. ${r.months.map((m: any) => `${m.text}: billed ${rupees(m.billed)}, received ${rupees(m.received)}`).join('. ')}`;
  }

  download(): void {
    downloadCsv(`user-charges-wards-${this.from.slice(0, 7)}-to-${this.to.slice(0, 7)}.csv`, this.d().wards, [{ key: 'wardNumber', label: 'Ward' }, { key: 'wardName', label: 'Name' }, { key: 'accounts', label: 'Accounts' }, { key: 'billedHomes', label: 'Homes billed' }, { key: 'missedDays', label: 'Days not collected' }, { key: 'billed', label: 'Billed' }, { key: 'received', label: 'Received' }, { key: 'percent', label: 'Share received (%)' }]);
  }
}
