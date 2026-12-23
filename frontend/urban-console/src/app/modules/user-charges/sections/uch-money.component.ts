import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { map } from 'rxjs/operators';
import { UchCounterItem, UchMoney, UchOptions, UchPage } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { dateText, moneyShort, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { UchListComponent } from './uch-list.component';
import { MODE_TEXT, can, monthFrom, monthOptions, num, rupees, stateTag, wardOptions } from '../uch-utils';

/** Collect (UCH-FR-008): one search over everything that can be owed, and the payment taken beside the answer. */
@Component({
  selector: 'app-uch-collect',
  standalone: true,
  imports: [...PJ_UI, UchToolsComponent],
  template: `
    <app-uch-tools #tools [o]="o()" (changed)="again()" />
    @let r = list;
    <section class="ptx-register" aria-label="What is owed">
      <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search what is owed" placeholder="Name, account, bill, fine, booking or vehicle" [(query)]="r.search" (search)="find()" [showFilters]="false" /></div>
      @if (!asked()) {
        <p class="ptx-muted uch-find">Type three letters or more: a name, an account, a fine, a booking, a pass or a vehicle number.</p>
        @if (deskFailed()) { <pj-error-state heading="We could not load your day" (retry)="day()" /> }
        @else if (desk(); as d) {
          <div class="pj-figures uch-figures">
            <pj-figure label="You received today" [value]="short(d.received)" [exact]="rupees(d.received)" [context]="d.receipts ? plural(d.receipts, 'receipt') : 'No receipts yet today'" />
            <pj-figure label="Cash in hand" [value]="short(by('CASH'))" [exact]="rupees(by('CASH'))" context="Hand it over when you close the day" />
            <pj-figure label="UPI, card and cheque" [value]="short(+d.received - by('CASH'))" [exact]="rupees(+d.received - by('CASH'))" [context]="others() || 'None today'" />
          </div>
          <div class="pj-cols even">
            <section class="uch-card" aria-labelledby="cd-last"><h2 id="cd-last">Your last receipts</h2>
              @if (d.last.length) { <ul class="uch-lines">@for (x of d.last; track x.receiptNo) { <li><div><b>{{ x.payerName || x.kindText }}</b><small>{{ x.receiptNo }}, {{ date(x.receiptDate) }}, {{ mode(x.paymentMode) }}@if (x.status !== 'VALID') {, cancelled}</small></div><span>{{ rupees(x.amount) }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('receipt', x.receiptNo)">Print again<span class="pj-sr-only"> {{ x.receiptNo }}</span></button></li> }</ul> }
              @else { <p class="ptx-muted">The receipts you give appear here, to print again.</p> }</section>
            @if (can(o(), 'bills.view')) {
              <section class="uch-card" aria-labelledby="cd-late"><div class="uch-block-head"><h2 id="cd-late">Overdue longest</h2>@if (d.lateCount > d.late.length) { <p class="ptx-muted">{{ d.late.length }} of {{ d.lateCount }}</p> }</div>
                @if (d.late.length) { <ul class="uch-lines">@for (x of d.late; track x.userNo) { <li><div><b>{{ x.name }}</b><small>{{ x.address }}@if (x.wardNumber) {, ward {{ x.wardNumber }}}</small><small class="uch-bad">{{ plural(x.daysLate, 'day') }} late</small></div><span>{{ rupees(x.due) }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="tools.pay('USER', x.userNo)">Take it<span class="pj-sr-only"> from {{ x.name }}</span></button></li> }</ul> }
                @else { <p class="ptx-muted">Nobody in your wards is late.</p> }</section>
            }
          </div>
        } @else { <pj-skeleton shape="block" height="112px" /><pj-skeleton shape="block" height="320px" /> }
      } @else if (r.failed()) { <pj-error-state heading="We could not search" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">What is owed, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Name</th><th scope="col">For</th><th scope="col" class="pj-col-md">Where</th><th scope="col" class="pj-num">To pay</th><th scope="col"><span class="pj-sr-only">Pay</span></th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="4" [columns]="5" [hideFrom]="{ md: [2], lg: [] }"></tbody> } @else {
              <tbody>@for (x of r.rows(); track x.refType + x.refNo) {
                <tr><td>{{ x.name || '–' }}<span class="pj-cell-sub">{{ x.refNo }}</span></td><td>{{ x.kindText }}</td><td class="pj-col-md">{{ x.where || '–' }}@if (x.wardNumber) { <span class="ptx-cell-note">Ward {{ x.wardNumber }}</span> }</td>
                  <td class="pj-num"><b>{{ rupees(x.due) }}</b></td>
                  <td class="uch-cell-act">@if (+x.due > 0 || x.refType === 'USER') { <button type="button" class="pj-btn" [class.pj-btn-main]="+x.due > 0" [class.pj-btn-secondary]="+x.due <= 0" (click)="tools.pay(x.refType, x.refNo)">{{ +x.due > 0 ? 'Take the payment' : 'Pay in advance' }}<span class="pj-sr-only"> from {{ x.name }}</span></button> }</td></tr>
              }</tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-search-line" heading="Nothing matches" text="Check the number, or try part of the name." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="result" many="results" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
  `,
})
export class UchCollectComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  private api = inject(UchService);
  readonly rupees = rupees;
  readonly asked = signal(false);
  readonly list = new PjRegister<UchCounterItem>((q) => this.api.get<UchPage<UchCounterItem>>('/counter', q), {});
  readonly desk = signal<any>(null);
  readonly deskFailed = signal(false);
  readonly can = can;
  readonly plural = plural;
  readonly date = dateText;
  readonly mode = (m: string) => MODE_TEXT[m] || m;
  readonly short = (v: UchMoney) => moneyShort(num(v));

  ngOnInit(): void {
    this.day();
  }

  day(): void {
    this.deskFailed.set(false);
    this.api.get('/desk').subscribe({ next: (d) => this.desk.set(d), error: () => this.deskFailed.set(true) });
  }

  by(mode: string): number {
    return Number(this.desk()?.modes.find((m: any) => m.mode === mode)?.amount || 0);
  }

  others(): string {
    return (this.desk()?.modes || []).filter((m: any) => m.mode !== 'CASH').map((m: any) => `${this.mode(m.mode)} ${m.count}`).join(', ');
  }

  /** After a payment: the day's sum changes, and so does the answer to a search. */
  again(): void {
    this.day();
    if (this.asked()) this.list.load();
  }

  find(): void {
    this.asked.set(this.list.search().trim().length >= 3);
    if (this.asked()) this.list.reload();
  }
}

interface OpenDay { day: string; receipts: number; cash: UchMoney; other: UchMoney }

/** Day close (UCH-FR-008): a collector counts their cash; somebody else counts it again before the bank. */
@Component({
  selector: 'app-uch-day-close',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, WorkRegisterComponent],
  template: `
    @if (mine(); as days) {
      <section class="uch-block" aria-labelledby="dc-mine">
        <h2 id="dc-mine">Your days to close</h2>
        @if (days.length) {
          <ul class="uch-days">@for (d of days; track d.day) {
            <li class="uch-card"><div><b>{{ date(d.day) }}</b><span>{{ d.receipts }} {{ d.receipts === 1 ? 'receipt' : 'receipts' }}</span></div>
              <dl><div><dt>Cash to hand over</dt><dd>{{ rupees(d.cash) }}</dd></div><div><dt>UPI, card, cheque</dt><dd>{{ rupees(d.other) }}</dd></div></dl>
              <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(close(d))">Close this day</button></li>
          }</ul>
        } @else { <p class="ptx-muted">Nothing to close. Days with receipts you gave appear here.</p> }
      </section>
    }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
    <pj-work-register #closes [spec]="spec()" [api]="api" />
  `,
})
export class UchDayCloseComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly api = inject(UchService);
  readonly mine = signal<OpenDay[] | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly rupees = rupees;
  readonly date = dateText;
  private register = viewChild.required(WorkRegisterComponent);

  readonly spec = computed<RegisterSpec>(() => ({
    path: '/day-closes', label: 'Closed days', one: 'closed day', many: 'closed days', placeholder: 'Collector', icon: 'ri-safe-2-line', emptyHeading: 'No closed days', emptyText: 'A day appears here once its collector closes it.', groupKey: 'status',
    groups: [{ value: 'SUBMITTED', text: 'To check', count: (p) => p.counts?.SUBMITTED }, { value: 'VERIFIED', text: 'Checked' }, { value: '', text: 'All' }],
    id: (x) => x.id, title: (x) => `${x.collector}, ${dateText(x.closeDate)}`, tag: (x) => stateTag(x.status, x.status === 'VERIFIED' ? (Number(x.variance) ? 'Checked, differs' : 'Checked') : 'To check'),
    columns: [{ head: 'Day', text: (x) => dateText(x.closeDate) }, { head: 'Collector', text: (x) => x.collector }, { head: 'Receipts', text: (x) => String(x.receiptCount), num: true, from: 'md' }, { head: 'Cash on receipts', text: (x) => rupees(x.systemCash), num: true }, { head: 'Cash counted', text: (x) => rupees(x.receivedCash ?? x.declaredCash), num: true }],
    facts: (x) => [...fact('Cash on receipts', rupees(x.systemCash)), ...fact('Counted by the collector', rupees(x.declaredCash)), ...fact('Counted again', rupees(x.receivedCash)), ...fact('Difference', Number(x.variance) ? rupees(x.variance) : ''), ...fact('UPI, card, cheque', rupees(x.systemNonCash)), ...fact('Checked by', x.verifiedBy), ...fact('Note', x.remark), ...fact('In the bank', x.banked ? 'Yes' : '')],
    actions: (x) => (x.status === 'SUBMITTED' && can(this.o(), 'dayclose.verify') && x.collector !== this.o().username ? [{ text: 'Count the cash', ask: () => ({
      heading: `Cash from ${x.collector}`, intro: `The receipts say ${rupees(x.systemCash)}; the collector counted ${rupees(x.declaredCash)}.`, path: `/day-closes/${x.id}/check`, saveText: 'Save the count',
      fields: [{ key: 'receivedCash', label: 'Cash you counted (₹)', kind: 'money', min: 0, value: x.declaredCash }, { key: 'remark', label: 'Note', kind: 'long', optional: true, hint: 'Needed when it differs from the receipts' }],
      rules: (v) => [[Number(v['receivedCash']) !== Number(x.systemCash) && !String(v['remark'] || '').trim(), 'remark', 'Say why it differs from the receipts']],
    }) }] : []),
  }));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    if (can(this.o(), 'dayclose.submit')) this.api.get<OpenDay[]>('/day-closes/mine').subscribe({ next: (d) => this.mine.set(d), error: () => this.mine.set([]) });
  }

  close(d: OpenDay): Ask {
    return {
      heading: `Close ${dateText(d.day)}`, intro: `Your receipts add up to ${rupees(d.cash)} in cash. After this no receipt can be added to the day.`, path: '/day-closes', saveText: 'Close the day',
      fields: [{ key: 'declaredCash', label: 'Cash you counted (₹)', kind: 'money', min: 0 }, { key: 'remark', label: 'Note', kind: 'long', optional: true, hint: 'If the cash differs from the receipts, say why' }], body: (v) => ({ ...v, closeDate: d.day }),
    };
  }

  answered(done: { text: string } | null): void {
    this.asking.set(null);
    if (!done) return;
    this.register().say(done.text);
    this.register().list.load();
    this.load();
  }
}

/** Bills (UCH-FR-006): the month's bills raised in one step, after seeing how many and how much. */
@Component({
  selector: 'app-uch-bills',
  standalone: true,
  imports: [AskDialogComponent, UchListComponent],
  template: `
    @if (can(o(), 'bills.run')) {
      <section class="uch-card uch-run" aria-labelledby="ub-run">
        <div><h2 id="ub-run">Raise the bills</h2><p class="ptx-muted">Works out every account for a month: the rate, days missed, concessions, older dues and late fee. Nobody is billed twice.</p></div>
        <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(run())">Raise bills</button>
      </section>
    }
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="raised($event)" /> }
    <app-uch-list kind="bills" [o]="o()" (navigate)="navigate.emit($event)" />
  `,
})
export class UchBillsComponent {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  readonly asking = signal<Ask | null>(null);
  readonly done = signal('');
  readonly can = can;
  private bills = viewChild.required(UchListComponent);

  run(): Ask {
    return {
      heading: 'Raise bills', path: '/bills/run', saveText: 'Raise these bills',
      fields: [{ key: 'period', label: 'Month', kind: 'select', value: monthFrom(0), options: monthOptions(0, -12) }, { key: 'wardId', label: 'Ward', kind: 'select', optional: true, none: 'The whole city', options: wardOptions(this.o()) }],
      preview: {
        ready: (v) => !!v['period'],
        load: (b) => this.api.post('/bills/run', { ...b, preview: true }).pipe(map((p: any) => ({
          rows: [{ label: 'Bills to raise', value: String(p.bills) }, { label: 'Total', value: rupees(p.amount), strong: true }], problem: p.bills ? undefined : 'Everybody is already billed for this month.',
          note: skippedText(p.skipped),
        }))),
      },
      body: (v) => ({ ...v, preview: false }),
      done: (r) => [r.message, skippedText(r.skipped)].filter(Boolean).join(' '),
    };
  }

  raised(d: { text: string } | null): void {
    this.asking.set(null);
    if (!d) return;
    this.done.set(d.text);
    this.bills().reload();
  }
}

/** Accounts left out of a run, and why. */
function skippedText(skipped: { reason: string; count: number; examples: string[] }[] | undefined): string | undefined {
  return skipped?.length ? `Left out: ${skipped.map((x) => `${x.count} (${x.reason.replace(/\.$/, '').toLowerCase()}), such as ${x.examples[0]}`).join('; ')}.` : undefined;
}
