import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { TplCounterItem, TplMoney, TplOptions, TplPage } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { dateText, moneyShort, plural } from '../../../shared/format/pj-format';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { MODE_TEXT, dayFrom, num, rupees } from '../tpl-utils';

/** Collect: everything waiting to be paid, the one due soonest first; found by any number or name and paid beside it. */
@Component({
  selector: 'app-tpl-collect',
  standalone: true,
  imports: [...PJ_UI, TplToolsComponent],
  template: `
    <app-tpl-tools #tools [o]="o()" (changed)="again()" (navigate)="navigate.emit($event)" />
    @if (desk(); as d) {
      <div class="pj-figures uch-figures">
        <pj-figure label="You received today" [value]="short(d.received)" [exact]="rupees(d.received)" [context]="d.receipts ? plural(d.receipts, 'receipt') : 'No receipts yet today'" />
        <pj-figure label="Cash in hand" [value]="short(by('CASH'))" [exact]="rupees(by('CASH'))" context="Hand it over when you close the day" />
        <pj-figure label="UPI, card and cheque" [value]="short(+d.received - by('CASH'))" [exact]="rupees(+d.received - by('CASH'))" [context]="others() || 'None today'" />
      </div>
    }
    @let r = list;
    <div class="tpl-collect">
      <section class="uch-block" aria-label="Waiting to be paid">
        <pj-filter-bar searchLabel="Search what is owed" placeholder="Name, mobile, application, property or survey number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
        @if (r.failed()) { <pj-error-state heading="We could not load what is owed" (retry)="r.load()" /> } @else {
          <div class="pj-table-wrap"><table class="pj-table" [attr.aria-busy]="r.loading()"><caption class="pj-sr-only">Waiting to be paid, {{ r.total() }} in all</caption>
            <thead><tr><th scope="col">Name</th><th scope="col">For</th><th scope="col" class="pj-col-md">Pay by</th><th scope="col" class="pj-num">To pay</th><th scope="col"><span class="pj-sr-only">Pay</span></th></tr></thead>
            @if (r.loading() && !r.rows().length) { <tbody pjSkeletonRows [rows]="5" [columns]="5" [hideFrom]="{ md: [2], lg: [] }"></tbody> } @else {
              <tbody>@for (x of r.rows(); track x.refNo) { <tr><td>{{ x.name || '–' }}<span class="pj-cell-sub tpl-words">{{ x.where }}</span></td><td>{{ x.kindText }}<span class="pj-cell-sub">{{ x.refNo }}</span></td><td class="pj-col-md">@if (x.payBy) { <span [class.uch-bad]="x.payBy < today">{{ date(x.payBy) }}</span> } @else { – }</td><td class="pj-num"><b>{{ rupees(x.due) }}</b></td>
                <td class="uch-cell-act"><button type="button" class="pj-btn pj-btn-main" (click)="tools.pay(x.refNo)">Take the payment<span class="pj-sr-only"> from {{ x.name }}</span></button></td></tr> }</tbody> }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-hand-coin-line" [heading]="r.narrowed() ? 'Nothing matches' : 'Nothing is waiting to be paid'" [text]="r.narrowed() ? 'Check the number, or try part of the name.' : 'Applications appear here once a fee is due.'" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="payment" many="payments" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /></div>
        }
      </section>
      @if (desk(); as d) {
        <section class="uch-card" aria-labelledby="tc-last"><h2 id="tc-last">Your last receipts</h2>
          @if (d.last.length) { <ul class="uch-lines">@for (x of d.last; track x.receiptNo) { <li><div><b>{{ x.payerName || x.refNo }}</b><small>{{ x.receiptNo }}, {{ date(x.receiptDate) }}, {{ mode(x.paymentMode) }}@if (x.status !== 'VALID') {, undone}</small></div><span>{{ rupees(x.amount) }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('receipt', x.receiptNo)">Print again<span class="pj-sr-only"> {{ x.receiptNo }}</span></button></li> }</ul> }
          @else { <p class="ptx-muted">The receipts you give appear here, to print again.</p> }</section>
      }
    </div>
  `,
})
export class TplCollectComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  private api = inject(TplService);
  readonly list = new PjRegister<TplCounterItem>((q) => this.api.get<TplPage<TplCounterItem>>('/counter', q), {});
  readonly desk = signal<any>(null);
  readonly rupees = rupees;
  readonly plural = plural;
  readonly date = dateText;
  readonly today = dayFrom(0);
  readonly mode = (m: string) => MODE_TEXT[m] || m;
  readonly short = (v: TplMoney) => moneyShort(num(v));

  ngOnInit(): void {
    this.again();
  }

  again(): void {
    this.list.load();
    this.api.get('/desk').subscribe({ next: (d) => this.desk.set(d), error: () => undefined });
  }

  by(mode: string): number {
    return Number(this.desk()?.modes.find((m: any) => m.mode === mode)?.amount || 0);
  }

  others(): string {
    return (this.desk()?.modes || []).filter((m: any) => m.mode !== 'CASH').map((m: any) => `${this.mode(m.mode)} ${m.count}`).join(', ');
  }
}
