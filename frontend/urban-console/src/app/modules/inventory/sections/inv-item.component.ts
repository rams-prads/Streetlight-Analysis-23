import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { InvItemDetail, InvItemStore, InvLot, InvOptions } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { UchChartComponent, UchColumn } from '../../user-charges/parts/uch-chart.component';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { InvLevelComponent } from '../parts/inv-level.component';
import { InvSheetsComponent } from '../parts/inv-sheets.component';
import { canNumber, numberAsk } from '../inv-care';
import { itemAsk, sendAsk } from '../inv-registers';
import { NEED_TEXT, STANDING, can, expiryText, lastsText, qty, rupees } from '../inv-utils';

/** One item (SRS INV-FR-001, 010): how full it is and how long it lasts, where every lot lies, what was used each month and every movement. */
@Component({
  selector: 'app-inv-item',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, InvLevelComponent, InvSheetsComponent, UchChartComponent, UchHistoryComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('items')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All items</button>
    <app-inv-sheets #sheets />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this item" (retry)="load()" /> }
    @else if (d(); as x) {
      <header class="uch-card inv-item-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>@if (x.nameTe) { <span lang="te">{{ x.nameTe }}</span>, }{{ x.categoryName }} <span class="pj-mono">{{ x.code }}</span></p></div>
        <div class="inv-item-now"><b>{{ qty(x.free, x.unit) }}</b><span>free to give</span></div>
        <div class="inv-item-say"><pj-tag [tone]="STANDING[x.standing].tone">{{ STANDING[x.standing].text }}</pj-tag><span>{{ lasts(x) }}</span></div>
        <app-inv-level class="inv-item-level" [x]="x" />
        <div class="pj-btn-row inv-item-acts">
          @if (may('request.ask')) { <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('ask')">Ask for material</button> }
          @if (may('stock.move') && x.free > 0) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(send(x))">Send to another store</button> }
          @if (may('stock.view')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="sheets.labels([{ path: 'i/' + x.code, name: x.name, te: x.nameTe, code: x.code }])">Print its label</button> }
          @if (canNumber(o(), x)) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(number(o(), x))">Number each one</button> }
          @if (may('items.manage')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(change(x))">Change</button> }
        </div>
      </header>
      @if (x.hazardous && x.careNote) { <div class="ptx-alert warn"><span><b>Handle with care.</b> {{ x.careNote }}</span></div> }
      <div class="inv-item">
        <div class="uch-side">
          @if (x.stores) {
            <section class="uch-card" aria-labelledby="ii-where"><div class="uch-block-head"><h2 id="ii-where">Where it lies</h2>@if (x.onTheWay) { <p class="ptx-muted">{{ qty(x.onTheWay, x.unit) }} on the way between stores</p> }</div>
              @if (x.numbered) { <p class="inv-only"><span><b>{{ qty(x.numbered, x.unit) }}</b> kept by number and lent one by one</span>@if (may('tools.manage', 'workers.view')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('tools?item=' + x.code)">See each one</button> }</p> }
              @for (s of x.stores; track s.code) {
                <div class="inv-lots"><div class="inv-lots-head"><h3><button type="button" class="pj-row-link" (click)="navigate.emit('stores/' + s.code)">{{ s.name }}</button></h3><span>{{ storeSum(s) }}</span></div>
                  <ul>@for (l of s.lots; track l.id; let i = $index) { <li [class.locked]="l.state === 'LOCKED'"><span class="inv-shelf">{{ l.bin || 'No shelf' }}</span><span>{{ lot(l) }}@if (first(s, l)) { <em>Given first</em> }</span>@if (expiry(l); as e) { <pj-tag [tone]="e.tone">{{ e.text }}</pj-tag> }<b>{{ qty(l.quantity, x.unit) }}</b></li> }</ul></div>
              } @empty { <pj-empty-state icon="ri-inbox-line" heading="None in any store" [text]="x.onOrder ? qty(x.onOrder, x.unit) + ' is on order.' : 'It appears here once goods are received.'" /> }</section>
          }
          @if (x.moves?.length) {
            <section class="uch-card" aria-labelledby="ii-moves"><div class="uch-block-head"><h2 id="ii-moves">Last movements</h2><button type="button" class="pj-link" (click)="navigate.emit('ledger?search=' + x.code)">All movements</button></div>
              <ul class="uch-lines">@for (m of x.moves; track m.number) { <li><div><b>{{ m.kindText }}</b><small>{{ date(m.at) }}, {{ m.store }}@if (m.refNo) {, <span class="pj-mono">{{ m.refNo }}</span>}</small></div><span [class.uch-less]="m.quantity > 0">{{ m.quantity > 0 ? '+' : '−' }}{{ qty(abs(m.quantity), x.unit) }}</span></li> }</ul></section>
          }
        </div>
        <div class="uch-side">
          @if (x.use) { <section class="uch-card" aria-labelledby="ii-use"><h2 id="ii-use">Used each month</h2>
            @if (used()) { <app-uch-chart [columns]="use()" [series]="['Used (' + x.unit + ')']" [about]="x.name + ' used each month'" first="Month" [plain]="true" height="220px" /> } @else { <p class="ptx-muted">Nothing has been given out in the last twelve months.</p> }</section> }
          @if (x.buying; as b) { @if (b.coming.length || b.prices.length || b.contracts.length) {
            <section class="uch-card" aria-labelledby="ii-buy"><h2 id="ii-buy">Buying it</h2>
              @if (b.coming.length) { <h3>On its way</h3><ul class="uch-lines">@for (c of b.coming; track c.orderNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('orders/' + c.orderNo)">{{ c.vendorName }}</button><small [class.uch-bad]="c.late">{{ c.dueOn ? (c.late ? 'Was due ' : 'Due ') + date(c.dueOn) : 'Here, to be inspected' }}</small></div><span>{{ qty(c.quantity, x.unit) }}</span></li> }</ul> }
              @if (b.contracts.length) { <h3>Rate contracts</h3><ul class="uch-lines">@for (c of b.contracts; track c.id) { <li><div><b>{{ c.vendorName }}</b><small>Until {{ date(c.validTo) }}</small></div><span>{{ rupees(c.withTax) }}</span></li> }</ul> }
              @if (b.prices.length) { <h3>Last prices, with tax</h3><ul class="uch-lines">@for (p of b.prices.slice(0, 5); track $index) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('orders/' + p.orderNo)">{{ date(p.on) }}</button><small>{{ p.vendorName }}, {{ qty(p.quantity, x.unit) }}</small></div><span>{{ rupees(p.price) }}</span></li> }</ul> }
            </section> } }
          <section class="uch-card" aria-labelledby="ii-about"><h2 id="ii-about">About it</h2><pj-summary-list [rows]="about()" /></section>
          @if (x.history?.length) { <section class="uch-card" aria-labelledby="ii-hist"><h2 id="ii-hist">What happened</h2><app-uch-history [rows]="x.history!" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="180px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvItemComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly code = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly sheets = viewChild.required(InvSheetsComponent);
  readonly d = signal<InvItemDetail | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly canNumber = canNumber;
  readonly number = numberAsk;
  readonly STANDING = STANDING;
  readonly qty = qty;
  readonly rupees = rupees;
  readonly date = dateText;
  readonly abs = Math.abs;
  readonly use = computed<UchColumn[]>(() => (this.d()?.use || []).map((u) => { const m = new Date(`${u.month}-01T00:00:00`); return { label: m.toLocaleDateString('en-IN', { month: 'short' }), name: m.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }), values: [u.quantity] }; }));
  readonly used = computed(() => this.use().some((u) => u.values[0] > 0));
  readonly about = computed<PjSummaryRow[]>(() => {
    const x = this.d()!, out: PjSummaryRow[] = [], add = (label: string, value: any, mono = false) => value != null && value !== '' && out.push({ label, value: String(value), mono });
    add('How much it is needed', NEED_TEXT[x.need]); add('Kept as', x.isAsset ? 'Used again and again' : 'Used up');
    add('Last price for one', x.rate ? rupees(x.rate) : ''); if (x.value != null) add('Worth in stock', rupees(x.value)); if (x.unitCost) add('Cost of one in stock', rupees(x.unitCost));
    add('On order', x.onOrder ? qty(x.onOrder, x.unit) : 'Nothing'); add('Days from order to delivery', x.leadDays); add('Keeps for', x.shelfDays ? `${x.shelfDays} days` : '');
    if (!x.hazardous) add('How to keep it', x.careNote); add('Its name on GeM', x.gemCategory); add('HSN code', x.hsn, true); add('GST', `${x.gstPercent}%`);
    return out;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvItemDetail>(`/items/${encodeURIComponent(this.code())}`).subscribe({ next: (x) => this.d.set(x), error: () => this.failed.set(!this.d()) });
  }

  may(...k: string[]): boolean {
    return can(this.o(), ...k);
  }

  lasts(x: InvItemDetail): string {
    return [lastsText(x), x.onOrder ? `${qty(x.onOrder, x.unit)} on order` : ''].filter(Boolean).join(', ');
  }

  storeSum(s: InvItemStore): string {
    const u = this.d()!.unit;
    return s.held > 0 ? `${qty(s.free, u)} free, ${qty(s.held, u)} kept aside` : `${qty(s.free, u)} free`;
  }

  lot(l: InvLot): string {
    return [l.lotNo ? `Lot ${l.lotNo}` : '', l.expiresOn ? `last day ${dateText(l.expiresOn)}` : '', l.state === 'LOCKED' ? `set apart: ${l.lockedFor}` : ''].filter(Boolean).join(', ') || `Since ${dateText(l.since)}`;
  }

  /** Lots come in the order they are given out; the mark helps only where there is a choice. */
  first(s: InvItemStore, l: InvLot): boolean {
    const good = s.lots.filter((x) => x.state === 'GOOD' && (x.daysLeft == null || x.daysLeft >= 0));
    return good.length > 1 && good[0].id === l.id;
  }

  expiry(l: InvLot) {
    return l.daysLeft != null && l.daysLeft <= 60 ? expiryText(l.daysLeft) : null;
  }

  send(x: InvItemDetail): Ask {
    return sendAsk(this.o(), this.api, x.stores?.find((s) => s.free > 0 && this.o().stores.some((m) => m.mine && m.code === s.code))?.code, x.code);
  }

  change(x: InvItemDetail): Ask {
    return itemAsk(this.o(), x);
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
