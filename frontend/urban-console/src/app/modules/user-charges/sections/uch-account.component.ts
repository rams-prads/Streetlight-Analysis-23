import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, moneyShort, monthText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, fact } from '../../../shared/register';
import { MiniMapComponent, PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { UchChartComponent, UchColumn } from '../parts/uch-chart.component';
import { UchHistoryComponent } from '../parts/uch-parts';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { concessionAsk } from '../uch-asks';
import { adjustAsk, disputeAsk } from '../uch-registers';
import { BUCKET_TEXT, CYCLE_TEXT, can, billedAs, num, rupees, stateTag } from '../uch-utils';

/** One account (UCH-FR-001, 006): who it is, what it is charged and why, what is owed, and every movement of money on it. */
@Component({
  selector: 'app-uch-account',
  standalone: true,
  imports: [...PJ_UI, UchChartComponent, AskDialogComponent, IconComponent, MiniMapComponent, UchHistoryComponent, UchToolsComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('accounts')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All accounts</button>
    <app-uch-tools #tools [o]="o()" (changed)="load()" />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this account" (retry)="load()" /> }
    @else if (u(); as x) {
      <header class="uch-card uch-acc-head">
        <div class="uch-acc-who">
          <h1>{{ x.name }}</h1>
          <p>{{ x.address }}@if (x.wardNumber) {, ward {{ x.wardNumber }}}</p>
          <p class="uch-acc-tags"><pj-tag [tone]="x.status === 'ACTIVE' ? 'done' : 'neutral'">{{ x.status === 'ACTIVE' ? 'Billed ' + cycle(x.cycle) : 'Closed' }}</pj-tag><span class="pj-mono">{{ x.userNo }}</span></p>
        </div>
        <div class="uch-acc-due"><span>{{ +x.due < 0 ? 'Paid in advance' : 'Owed now' }}</span><b>{{ rupees(+x.due < 0 ? -x.due : x.due) }}</b>
          @if (can(o(), 'payment.collect', 'payment.field') && x.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-main" (click)="tools.pay('USER', x.userNo)">Take a payment</button> }</div>
      </header>
      <div class="pj-cols even">
        <div class="uch-side">
        <section class="uch-card" aria-labelledby="ua-owe">
          <h2 id="ua-owe">What is owed</h2>
          @if (owed().length) { <pj-summary-list [rows]="owed()" /> } @else { <p class="ptx-muted">Nothing is owed.</p> }
          @if (x.concessions.length) { <h3>Concessions</h3><ul class="uch-lines">@for (c of x.concessions; track c.concessionNo) { <li><div><b>{{ c.name }}</b><small>{{ c.percent }}% off, {{ date(c.validFrom) }} to {{ date(c.validTo) }}</small></div><pj-tag [tone]="tag(c.state).tone">{{ words(c.state) }}</pj-tag></li> }</ul> }
          <div class="pj-btn-row">
            @if (can(o(), 'concession.ask') && kinds().length) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(concession(x.userNo))">Ask for a concession</button> }
            @if (can(o(), 'dispute.decide', 'concession.ask')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(dispute(o(), 'USER', x.userNo))">Record a dispute</button> }
            @if (can(o(), 'adjust.ask') && +x.due > 0) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(adjust('WRITE_OFF', 'USER', x.userNo))">Ask for a write-off</button> }
            @if (can(o(), 'adjust.ask') && +x.due < 0) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(adjust('REFUND', 'USER', x.userNo, -x.due))">Ask for a refund</button> }
          </div>
        </section>
        <section class="uch-card" aria-labelledby="ua-charge">
          <h2 id="ua-charge">What it is charged</h2>
          @if (x.month.missing) { <p class="pj-citizen-note warn">{{ x.month.missing }}</p> } @else { <p class="uch-charge"><b>{{ rupees(x.month.amount) }}</b> a month<small>{{ x.month.working }}</small></p> }
          <pj-summary-list [rows]="about()" />
          @if (can(o(), 'users.manage') && x.status === 'ACTIVE') {
            <div class="pj-btn-row">@if (x.source !== 'VENDOR') { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(changeAsk(x))">Change the kind or size</button> }<button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(closeAsk(x))">Close the account</button></div>
          }
        </section>
        </div>
        <div class="uch-side">
        <section class="uch-card" aria-labelledby="ua-year">
          <div class="uch-block-head"><h2 id="ua-year">The last 12 months</h2>@if (year().length) { <p class="ptx-muted">{{ yearLine() }}</p> }</div>
          @if (year().length) { <app-uch-chart [columns]="year()" [series]="['Billed', 'Paid']" about="Billed and paid in each of the last 12 months" first="Month" height="210px" /> } @else if (rows()) { <p class="ptx-muted">Nothing was billed or paid in this time.</p> } @else { <pj-skeleton shape="block" height="210px" /> }
        </section>
        @if (x.latitude != null) { <section class="uch-card" aria-labelledby="ua-map"><h2 id="ua-map">Where it is</h2><pj-mini-map [lat]="x.latitude" [lng]="x.longitude" [label]="'Map of ' + x.name" /></section> }
        </div>
      </div>
      <section class="uch-block" aria-labelledby="ua-st">
        <div class="uch-block-head"><h2 id="ua-st">Every movement</h2><button type="button" class="pj-link" (click)="navigate.emit('bills?state=&search=' + x.userNo)">Its bills</button></div>
        @if (rows(); as st) {
          @if (st.length) {
            <div class="pj-table-wrap"><table class="pj-table"><caption class="pj-sr-only">Every movement on {{ x.userNo }}</caption>
              <thead><tr><th scope="col">Day</th><th scope="col">What</th><th scope="col" class="pj-num">Amount</th><th scope="col" class="pj-num">Owed after</th></tr></thead>
              <tbody>@for (r of shown(); track $index) { <tr><td>{{ date(r.date) }}</td><td>{{ r.text }}@if (r.reference) { <span class="ptx-cell-note">{{ r.reference }}</span> }</td><td class="pj-num" [class.uch-less]="+r.amount < 0">{{ +r.amount < 0 ? '– ' + rupees(-r.amount) : rupees(r.amount) }}</td><td class="pj-num">{{ +r.balance < 0 ? rupees(-r.balance) + ' in advance' : rupees(r.balance) }}</td></tr> }</tbody></table></div>
            @if (st.length > shown().length) { <button type="button" class="pj-link" (click)="all.set(true)">Show all {{ st.length }}</button> }
          } @else { <p class="ptx-muted">Nothing has been billed or paid yet.</p> }
        }
      </section>
      <section class="uch-card" aria-labelledby="ua-hist"><h2 id="ua-hist">What happened</h2>@if (x.history.length) { <app-uch-history [rows]="x.history" /> } @else { <p class="ptx-muted">Nothing yet.</p> }</section>
    } @else { <pj-skeleton shape="block" height="320px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchAccountComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  readonly u = signal<any>(null);
  readonly rows = signal<any[] | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly all = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly rupees = rupees;
  readonly date = dateText;
  readonly can = can;
  readonly dispute = disputeAsk;
  readonly adjust = adjustAsk;
  readonly tag = (s: string) => stateTag(s, '');
  readonly words = (s: string) => ({ ASKED: 'Asked', GIVEN: 'Given', REFUSED: 'Refused', ENDED: 'Ended' })[s] || s;
  readonly cycle = (c: string) => (CYCLE_TEXT[c] || c).toLowerCase();
  private readonly months = signal<{ month: string; billed: any; paid: any }[]>([]);
  /** Empty when nothing happened in the year: twelve bare months say less than a sentence does. */
  readonly year = computed<UchColumn[]>(() => {
    const m = this.months();
    return m.some((x) => num(x.billed) || num(x.paid)) ? m.map((x) => ({ label: monthText(x.month).slice(0, 3), name: monthText(x.month), values: [Number(x.billed), Number(x.paid)] })) : [];
  });
  readonly yearLine = computed(() => {
    const sum = (i: number) => this.year().reduce((n, c) => n + c.values[i], 0);
    return `${moneyShort(sum(0))} billed, ${moneyShort(sum(1))} paid`;
  });
  /** Newest first; the server sends them in the order they happened. */
  readonly shown = computed(() => {
    const r = [...(this.rows() || [])].reverse();
    return this.all() ? r : r.slice(0, 10);
  });
  readonly kinds = computed(() => this.o().concessionKinds.filter((k) => k.groups.includes(this.o().categories.find((c) => c.code === this.u()?.categoryCode)?.grp || '')));

  readonly about = computed<PjSummaryRow[]>(() => {
    const x = this.u(), w = x.waste;
    return [...fact('Billed as', x.categoryName), ...fact('Size', x.sizeText), ...fact('Kind set by', x.categoryBy === 'OFFICER' ? 'An officer' : ''), ...fact('Came from', x.sourceText), ...fact('Property', x.upin, true), ...fact('Licence', x.licenceNo, true), ...fact('Mobile', x.mobile),
      ...fact('Billed from', x.startOn ? dateText(x.startOn) : ''), ...fact('Billed up to', x.billedTo ? dateText(x.billedTo) : ''), ...fact('Closed on', x.closedOn ? `${dateText(x.closedOn)}. ${x.closeReason || ''}` : ''),
      ...fact('Big generator', w?.isBulk ? `Yes, about ${w.dailyKg || '–'} kg a day` : '')];
  });
  readonly owed = computed<PjSummaryRow[]>(() => Object.entries(this.u()?.buckets || {}).filter(([, v]) => num(v as any)).map(([k, v]) => ({ label: BUCKET_TEXT[k] || k, value: rupees(Math.abs(Number(v))) })));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    const path = `/users/${encodeURIComponent(this.no())}`;
    this.api.get(path).subscribe({ next: (x) => this.u.set(x), error: () => this.failed.set(true) });
    this.api.get<{ rows: any[]; months: any[] }>(`${path}/statement`).subscribe({ next: (s) => { this.months.set(s.months); this.rows.set(s.rows); }, error: () => this.rows.set([]) });
  }

  concession(no: string): Ask {
    return concessionAsk(no, this.kinds());
  }

  changeAsk(x: any): Ask {
    return {
      heading: `Change ${x.name}`, intro: 'What you set here stays, whatever the registers say. It counts from the next bill.', method: 'put', path: `/users/${x.userNo}`, saveText: 'Save the change',
      fields: [
        { key: 'categoryCode', label: 'Billed as', kind: 'select', value: x.categoryCode, options: billedAs(this.o()) },
        { key: 'cycle', label: 'Billed', kind: 'select', value: x.cycle, options: this.o().cycles.map((c) => ({ value: c, text: CYCLE_TEXT[c] || c })) },
        { key: 'areaSqft', label: 'Built-up area (sq ft)', kind: 'number', min: 1, optional: true, value: x.areaSqft ?? '' }, { key: 'beds', label: 'Beds', kind: 'number', min: 1, optional: true, value: x.beds ?? '' },
        { key: 'rooms', label: 'Rooms', kind: 'number', min: 1, optional: true, value: x.rooms ?? '' }, { key: 'kgPerDay', label: 'Waste a day (kg)', kind: 'number', min: 0.1, optional: true, value: x.kgPerDay ?? '' },
        { key: 'mobile', label: 'Mobile number', kind: 'mobile', optional: true, value: x.mobile || '' }, { key: 'reason', label: 'Why', kind: 'long', min: 5 },
      ],
    };
  }

  closeAsk(x: any): Ask {
    return {
      heading: `Close ${x.userNo}`, intro: 'No more bills are raised after the day it closes. What is owed stays owed.', danger: true, path: `/users/${x.userNo}/close`, saveText: 'Close the account',
      fields: [{ key: 'closedOn', label: 'Last day', kind: 'date' }, { key: 'reason', label: 'Why', kind: 'long', min: 5 }],
    };
  }

  answered(d: { text: string } | null): void {
    this.asking.set(null);
    if (!d) return;
    this.done.set(d.text);
    this.load();
  }
}
