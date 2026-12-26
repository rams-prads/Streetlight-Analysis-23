import { Component, OnInit, computed, inject, input, signal, viewChild } from '@angular/core';
import { newKey } from '../../modules/water/water-utils';
import { dateText, moneyExact, moneyShort, plural } from '../format/pj-format';
import { Ask, AskDialogComponent, RegisterApi, WorkRegisterComponent } from '../register';
import { PJ_UI, PjRegister } from '../ui';
import { FeeReceiptComponent } from './fee-receipt.component';
import { FeeDesk, FeeDue, closeAsk, closesSpec, modeText, payAsk, receiptsSpec, refundsSpec } from './fee-utils';

/** The pages of a module's fee desk, each one an item of its side menu. */
export type FeePage = 'collect' | 'receipts' | 'days' | 'refunds';
export const FEE_PAGES: FeePage[] = ['collect', 'receipts', 'days', 'refunds'];

/**
 * The fee desk of a module that charges for its applications: the cashier takes what is owed and closes the day, the office
 * receives the cash, and the Commissioner decides what is given back. The same pages serve every such module.
 */
@Component({
  selector: 'pj-fee-desk',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, WorkRegisterComponent, FeeReceiptComponent],
  template: `
    <pj-fee-receipt #receipt [api]="api()" [module]="module()" />
    @if (said(); as text) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ text }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="said.set('')">Dismiss</button></div> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api()" (closed)="answered($event)" /> }

    @switch (page()) {
      @case ('collect') {
        @if (desk(); as d) {
          <div class="pj-figures">
            <pj-figure label="You received today" [value]="short(d.received)" [exact]="money(d.received)" [context]="d.receipts ? plural(d.receipts, 'receipt') : 'No receipts yet today'" />
            <pj-figure label="Cash in hand" [value]="short(by('CASH'))" [exact]="money(by('CASH'))" context="Hand it over when you close the day" />
            <pj-figure label="UPI and card" [value]="short(d.received - by('CASH'))" [exact]="money(d.received - by('CASH'))" [context]="others() || 'None today'" />
          </div>
        }
        @let r = due;
        <div class="fee-split">
          <section class="ptx-register" aria-label="Waiting to be paid">
            <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search what is owed" placeholder="Name, mobile or application number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" /></div>
            @if (r.failed()) { <pj-error-state heading="We could not load what is owed" (retry)="r.load()" /> } @else {
              <div class="pj-table-wrap"><table class="pj-table" [attr.aria-busy]="r.loading()"><caption class="pj-sr-only">Waiting to be paid, {{ r.total() }} in all</caption>
                <thead><tr><th scope="col">Name</th><th scope="col">For</th><th scope="col" class="pj-num">To pay</th><th scope="col"><span class="pj-sr-only">Pay</span></th></tr></thead>
                @if (r.loading() && !r.rows().length) { <tbody pjSkeletonRows [rows]="5" [columns]="4"></tbody> } @else {
                  <tbody>@for (x of r.rows(); track x.refNo) {
                    <tr><td>{{ x.name }}<span class="pj-cell-sub">{{ x.mobile || '' }}</span></td><td>{{ x.title }}<span class="pj-cell-sub">{{ x.refNo }}</span></td><td class="pj-num"><b>{{ money(x.due) }}</b></td>
                      <td class="fee-act"><button type="button" class="pj-btn pj-btn-main" (click)="take(x)">Take the payment<span class="pj-sr-only"> from {{ x.name }}</span></button></td></tr>
                  }</tbody>
                }
              </table>
              @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-hand-coin-line" [heading]="r.search().trim() ? 'Nothing matches' : 'Nothing is waiting to be paid'" [text]="r.search().trim() ? 'Check the number, or try part of the name.' : 'Applications appear here once a fee is due.'" /> }
              <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="payment" many="payments" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /></div>
            }
          </section>
          @if (desk(); as d) {
            <section class="fee-card" aria-labelledby="fee-last"><h2 id="fee-last">Your last receipts</h2>
              @if (d.last.length) {
                <ul>@for (x of d.last; track x.receiptNo) { <li><div><b>{{ x.payerName || x.refNo }}</b><small>{{ x.receiptNo }}</small><small>{{ date(x.date) }}, {{ mode(x.mode) }}</small></div><div class="fee-last"><b>{{ money(x.amount) }}</b><button type="button" class="pj-btn pj-btn-tertiary" (click)="receipt.show(x.receiptNo)">Print again<span class="pj-sr-only"> {{ x.receiptNo }}</span></button></div></li> }</ul>
              } @else { <p>The receipts you give appear here, to print again.</p> }
            </section>
          }
        </div>
      }
      @case ('days') {
        @if (desk()?.cashier) {
          <section class="fee-card" aria-labelledby="fee-open"><h2 id="fee-open">Your open days</h2>
            @if (desk()!.openDays.length) {
              <ul>@for (x of desk()!.openDays; track x.date) { <li><div><b>{{ date(x.date) }}</b><small>{{ plural(x.receipts, 'receipt') }}: {{ money(x.cash) }} in cash, {{ money(x.other) }} by UPI and card</small></div><button type="button" class="pj-btn pj-btn-main" (click)="asking.set(close(x))">Close the day<span class="pj-sr-only"> {{ date(x.date) }}</span></button></li> }</ul>
            } @else { <p>Every day with receipts is closed.</p> }
          </section>
        }
        @if (desk(); as d) { <pj-work-register [spec]="d.canCheck ? toCheck : mine" [api]="api()" /> }
      }
      @case ('receipts') { <pj-work-register [spec]="given" [api]="api()" /> }
      @case ('refunds') { <pj-work-register [spec]="back" [api]="api()" /> }
    }
  `,
  styles: `
    :host { display: flex; flex-direction: column; gap: var(--pj-space-4); min-width: 0; }
    :host > pj-fee-receipt { display: contents; }
    .ptx-notice { margin: 0; }
    .fee-split { display: grid; gap: var(--pj-space-4); grid-template-columns: minmax(0, 1fr); align-items: start; }
    .fee-act { text-align: right; white-space: nowrap; }
    .fee-card { display: grid; gap: var(--pj-space-2); min-width: 0; padding: var(--pj-space-4) var(--pj-space-5); background: var(--pj-surface); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); }
    .fee-card h2 { margin: 0; font-size: var(--pj-text-heading); color: var(--pj-navy); }
    .fee-card p { margin: 0; color: var(--pj-slate); }
    .fee-card ul { margin: 0; padding: 0; list-style: none; }
    .fee-card li { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--pj-space-2) var(--pj-space-4); padding: var(--pj-space-3) 0; border-top: 1px solid var(--pj-line-soft); }
    .fee-card li:first-child { border-top: 0; }
    .fee-card li > div:first-child { flex: 1 1 11rem; min-width: 0; }
    .fee-card small { display: block; color: var(--pj-slate); font-size: var(--pj-text-small); }
    .fee-last { display: grid; justify-items: end; font-variant-numeric: tabular-nums; }
    @media (min-width: 1024px) { .fee-split { grid-template-columns: minmax(0, 2.2fr) minmax(280px, 1fr); } }
  `,
})
export class FeeDeskComponent implements OnInit {
  readonly api = input.required<RegisterApi>();
  readonly page = input.required<string>();
  /** The module's name, for the printed receipt. */
  readonly module = input('');
  private receipt = viewChild.required<FeeReceiptComponent>('receipt');
  readonly desk = signal<FeeDesk | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly said = signal('');
  readonly due = new PjRegister<FeeDue>((q) => this.api().get('/money/due', q), {});
  readonly given = receiptsSpec((r) => this.receipt().show(r.receiptNo));
  readonly toCheck = closesSpec(true);
  readonly mine = closesSpec(false);
  readonly back = refundsSpec();
  readonly money = moneyExact;
  readonly short = moneyShort;
  readonly date = dateText;
  readonly mode = modeText;
  readonly plural = plural;
  readonly close = closeAsk;
  readonly others = computed(() => (this.desk()?.modes || []).filter((m) => m.mode !== 'CASH').map((m) => `${modeText(m.mode)} ${m.count}`).join(', '));

  ngOnInit(): void {
    this.again();
  }

  again(): void {
    if (this.page() === 'collect') this.due.load();
    if (this.page() === 'collect' || this.page() === 'days') this.api().get<FeeDesk>('/money/desk').subscribe({ next: (d) => this.desk.set(d), error: () => undefined });
  }

  by(mode: string): number {
    return Number(this.desk()?.modes.find((m) => m.mode === mode)?.amount || 0);
  }

  take(x: FeeDue): void {
    this.said.set('');
    this.asking.set(payAsk(x, newKey()));
  }

  answered(done: { text: string; answer: any } | null): void {
    this.asking.set(null);
    if (!done) return;
    this.said.set(done.text);
    const closed = this.page() === 'days';
    if (closed) this.desk.set(null); // the list of closed days is drawn afresh with the new one in it
    this.again();
    if (done.answer?.receiptNo) this.receipt().show(done.answer.receiptNo);
  }
}
