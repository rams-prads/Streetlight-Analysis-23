import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { InvOptions, InvOrder, InvOrderLine } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { InvCountInComponent } from '../dialogs/inv-count-in.component';
import { daysLate, extendAsk, orderTag, receiptTag } from '../inv-buying';
import { InvSheetsComponent } from '../parts/inv-sheets.component';
import { reasonAsk } from '../inv-registers';
import { can, num, qty, rupees } from '../inv-utils';
import { InvStep } from './inv-purchase.component';

/** From the order going out to its bill being passed. The last step is for those who see money. */
export function orderSteps(x: Pick<InvOrder, 'state' | 'orderedOn' | 'receipts' | 'dueOn'>, money: boolean): InvStep[] {
  const good = x.receipts.filter((r) => r.state !== 'CANCELLED'), worth = good.filter((r) => num(r.value)), over = x.state === 'DONE' || x.state === 'CLOSED';
  const passed = worth.length > 0 && worth.every((r) => r.bill?.status === 'PASSED');
  const names = ['Ordered', 'Goods have come', 'All received', ...(money ? ['Bill passed'] : [])];
  const at = x.state === 'CANCELLED' ? 1 : over ? (passed || !money ? names.length : 3) : good.length ? 2 : 1;
  return names.map((name, i) => ({ name, state: i < at ? 'done' : i > at ? 'next' : x.state === 'CANCELLED' ? 'stopped' : 'now', at: i === 0 ? x.orderedOn : i === 1 && good.length ? good[0].cameOn : null }));
}

/** One order (SRS INV-FR-006): what has come of it, what is late, and what each delivery was worth. */
@Component({
  selector: 'app-inv-order',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, InvCountInComponent, InvSheetsComponent, UchHistoryComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('orders')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All orders</button>
    <app-inv-sheets #sheets />
    @if (done(); as t) { <div class="ptx-alert ptx-notice" [class.ok]="t.ok" [class.error]="!t.ok" [attr.role]="t.ok ? 'status' : 'alert'"><span>{{ t.text }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set(null)">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this order" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.vendor.name }}</h1><p>{{ x.title }} <span class="pj-mono">{{ x.orderNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag>@if (x.dueOn) { <span [class.uch-bad]="x.lateDays > 0">{{ x.lateDays > 0 ? 'Was due' : 'Next due' }} {{ date(x.dueOn) }}</span> }</div>
        @if (x.amount != null) { <div class="inv-item-now"><b>{{ rupees(x.amount) }}</b><span>with tax</span></div> }
        <ol class="tpl-steps" aria-label="Where it stands">@for (s of steps(x); track s.name) { <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stopped]="s.state === 'stopped'" [attr.aria-current]="s.state === 'now' ? 'step' : null"><span>{{ s.name }}</span>@if (s.at) { <small>{{ date(s.at) }}</small> }</li> }</ol>
      </header>
      <div class="inv-item">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="io-what"><h2 id="io-what">What was ordered</h2>
            <ul class="inv-olines">@for (l of x.lines; track l.lineNo) {
              <li><div class="inv-oline-top"><button type="button" class="pj-link inv-cell-name" (click)="navigate.emit('items/' + l.code)">{{ l.name }}</button><b>{{ qty(l.quantity, l.unit) }}</b></div>@if (l.spec) { <small>{{ l.spec }}</small> }
                <span class="inv-got" role="img" [attr.aria-label]="got(l)"><i [style.width.%]="100 * l.received / l.quantity"></i><i class="wait" [style.width.%]="100 * l.waiting / l.quantity"></i></span>
                <small>{{ got(l) }}</small><small>{{ dues(l) }}</small></li> }</ul></section>
          <section class="uch-card" aria-labelledby="io-came"><h2 id="io-came">What has come</h2>
            <ul class="uch-lines">@for (g of x.receipts; track g.receiptNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('receipts/' + g.receiptNo)">{{ date(g.cameOn) }}, challan {{ g.challanNo }}</button><small>{{ about(g) }}</small></div><pj-tag [tone]="receipt(g).tone">{{ receipt(g).text }}</pj-tag></li> } @empty { <li class="uch-none">Nothing yet.</li> }</ul></section>
        </div>
        <div class="uch-side tpl-case-do inv-act">
          @if (x.can.receive) { <section class="uch-card tpl-do" aria-labelledby="io-do"><h2 id="io-do">Have goods come?</h2><p>Count them against the supplier’s challan. Someone else then inspects them.</p><button type="button" class="pj-btn pj-btn-main" (click)="counting.set(true)">Count the goods in</button></section> }
          @else if (toInspect(x); as n) { <section class="uch-card" aria-labelledby="io-w"><h2 id="io-w">Where it stands</h2><p>The goods are here and wait to be inspected.</p><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('receipts/' + n)">Open the delivery</button></section> }
          @if (x.can.remind || x.can.extend) {
            <section class="uch-card" aria-labelledby="io-f"><h2 id="io-f">{{ x.lateDays > 0 ? late(x.lateDays) : 'Following it up' }}</h2><p class="ptx-muted">A penalty of {{ x.percentAWeek }}% a week is taken from the bill, {{ x.mostPercent }}% at the most.</p>
              <div class="inv-two">@if (x.can.remind) { <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="remind()">Remind them</button> }@if (x.can.extend) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(extend(x))">Give more time</button> }</div></section>
          }
          <section class="uch-card" aria-labelledby="io-a"><h2 id="io-a">The order</h2><pj-summary-list [rows]="facts()" /><button type="button" class="pj-btn pj-btn-secondary" (click)="sheets.paper('order', x.orderNo)">Print the order</button></section>
          @if (x.closeReason) { <p class="uch-card uch-why">{{ x.closeReason }}</p> }
          @if (x.can.close) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(stop('close'))">Close it, the rest will not come</button> }
          @if (x.can.cancel) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(stop('cancel'))">Cancel this order</button> }
          <section class="uch-card" aria-labelledby="io-hist"><h2 id="io-hist">What happened</h2><app-uch-history [rows]="x.history" /></section>
        </div>
      </div>
      <app-inv-count-in [order]="x" [open]="counting()" (closed)="counted($event)" />
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvOrderComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly sheets = viewChild.required(InvSheetsComponent);
  readonly r = signal<InvOrder | null>(null);
  readonly failed = signal(false);
  readonly done = signal<{ ok: boolean; text: string } | null>(null);
  readonly busy = signal(false);
  readonly counting = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly path = computed(() => `/orders/${encodeURIComponent(this.no())}`);
  readonly qty = qty;
  readonly rupees = rupees;
  readonly date = dateText;
  readonly tag = orderTag;
  readonly late = (n: number) => `It is ${daysLate(n)}`;
  readonly extend = extendAsk;
  readonly facts = computed<PjSummaryRow[]>(() => {
    const x = this.r()!, out: PjSummaryRow[] = [], add = (label: string, value: any, mono = false) => value && out.push({ label, value: String(value), mono });
    add('Placed on', `${dateText(x.orderedOn)}, by ${x.orderedBy}`); add('How it was bought', x.route); add('Order number on GeM', x.gemNo, true); add('Tender or bid', x.reference, true); add('Deliver to', x.storeName); add('Supplier’s number', x.vendor.number, true); add('Mobile', x.vendor.mobile, true); add('GST number', x.vendor.gstin, true);
    add('Set aside in Finance', x.commitmentNo && `${x.commitmentNo}${x.released ? ', what was left is free again' : ''}`); add('Other terms', x.terms);
    return out;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvOrder>(this.path()).subscribe({ next: (x) => this.r.set(x), error: () => this.failed.set(!this.r()) });
  }

  steps(x: InvOrder): InvStep[] {
    return orderSteps(x, can(this.o(), 'value.view') && !!x.commitmentNo);
  }

  got(l: InvOrderLine): string {
    return l.received >= l.quantity ? 'All of it received' : [l.received ? `${qty(l.received, l.unit)} received` : '', l.waiting ? `${qty(l.waiting, l.unit)} to be inspected` : '', l.left ? `${qty(l.left, l.unit)} to come` : ''].filter(Boolean).join(', ');
  }

  dues(l: InvOrderLine): string {
    return l.due.length === 1 ? `Due ${dateText(l.due[0].on)}${l.due[0].on !== l.due[0].firstOn ? `, first ${dateText(l.due[0].firstOn)}` : ''}` : `Due in parts: ${l.due.map((d) => `${qty(d.quantity, l.unit)} by ${dateText(d.on)}`).join(', ')}`;
  }

  receipt(g: InvOrder['receipts'][number]) {
    if (g.state === 'INSPECTED' && !num(g.value)) return { tone: 'done' as const, text: can(this.o(), 'value.view') ? 'Nothing accepted' : 'Inspected' };
    return receiptTag({ ...g, stateText: g.state === 'COUNTED' ? 'To be inspected' : 'Called off' });
  }

  about(g: InvOrder['receipts'][number]): string {
    return [num(g.value) ? `${rupees(g.value)} accepted` : '', g.lateDays ? daysLate(g.lateDays) : '', num(g.penalty) ? `penalty ${rupees(g.penalty)}` : '', g.bill ? `bill ${g.bill.billNo}` : ''].filter(Boolean).join(', ');
  }

  toInspect(x: InvOrder): string {
    return x.receipts.find((g) => g.state === 'COUNTED')?.receiptNo || '';
  }

  stop(how: 'close' | 'cancel'): Ask {
    return how === 'close' ? reasonAsk('Close this order', `${this.path()}/close`, 'Close it', 'What came is still paid for. The money set aside for the rest is free again.')
      : reasonAsk('Cancel this order', `${this.path()}/cancel`, 'Cancel it', 'The supplier is told, the money set aside is free again, and the purchase can be ordered anew.');
  }

  remind(): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.api.post<{ message: string }>(`${this.path()}/remind`).subscribe({ next: (r) => { this.busy.set(false); this.done.set({ ok: true, text: r.message }); this.load(); }, error: (e) => { this.busy.set(false); this.done.set({ ok: false, text: refusalText(e) }); } });
  }

  counted(r: { receiptNo: string } | null): void {
    this.counting.set(false);
    if (r) this.navigate.emit(`receipts/${r.receiptNo}`);
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set({ ok: true, text: r.text });
    this.load();
  }
}
