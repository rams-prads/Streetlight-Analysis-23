import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvPurchase, InvPurchaseLine } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { suppliersFrom } from '../inv-buying';
import { InvPaper, InvPapersComponent } from '../parts/inv-papers.component';
import { dayFrom, qty, rupees } from '../inv-utils';

export interface OfferLine { l: InvPurchaseLine; rate: number | null; gst: number | null }

/** What a line of an offer comes to with tax, as the server works it out. */
export const lineTotal = (y: Pick<OfferLine, 'l' | 'rate' | 'gst'>): number => (y.rate! > 0 && y.gst != null && y.gst >= 0 ? Math.round(y.l.quantity * y.rate! * (100 + Number(y.gst))) / 100 : 0);

/** One supplier's offer (SRS INV-FR-005): the price of every item, so that offers can be put side by side. */
@Component({
  selector: 'app-inv-offer',
  standalone: true,
  imports: [...PJ_UI, FormsModule, InvPapersComponent],
  template: `
    <pj-side-panel class="inv-count" [open]="open()" heading="Add an offer" (closed)="closed.emit(null)">
      <form class="inv-count-form" (submit)="$event.preventDefault(); save()" novalidate>
        <p class="ptx-muted">{{ purchase().route.makers ? 'As GeM shows it.' : 'As the supplier wrote it.' }} Give the price of every item, so that offers can be compared.</p>
        <fieldset class="pj-choices"><legend>From</legend>
          <label class="pj-choice"><input type="radio" name="who" value="known" [(ngModel)]="f.who" /><span>A supplier the city knows</span></label>
          <label class="pj-choice"><input type="radio" name="who" value="new" [(ngModel)]="f.who" /><span>Another firm<small class="pj-choice-help">It has to be added in Finance before an order can go to it</small></span></label></fieldset>
        <div class="uch-form">
          @if (f.who === 'known') { <pj-field label="Supplier" [error]="tried() && !f.vendorId ? 'Choose the supplier' : ''"><select class="pj-input" name="vendorId" [(ngModel)]="f.vendorId"><option value="">Choose</option>@for (s of suppliers(); track s.value) { <option [value]="s.value">{{ s.text }}</option> }</select></pj-field> }
          @else { <pj-field label="Name of the firm" [error]="tried() && f.vendorName.trim().length < 3 ? 'Enter its name' : ''"><input class="pj-input" name="vendorName" maxlength="200" [(ngModel)]="f.vendorName" /></pj-field> }
          @if (purchase().route.makers) { <pj-field label="Maker" hint="Offers on GeM are compared maker by maker" [error]="tried() && !f.maker.trim() ? 'Enter the maker' : ''"><input class="pj-input" name="maker" maxlength="120" [(ngModel)]="f.maker" /></pj-field> }
        </div>
        <table class="inv-prices"><caption>Prices, before tax</caption>
          <thead><tr><th scope="col">Item</th><th scope="col">Price of one (₹)</th><th scope="col">GST (%)</th><th scope="col">In all, with tax</th></tr></thead>
          <tbody>@for (y of lines(); track y.l.lineNo; let i = $index) { <tr>
            <th scope="row">{{ y.l.name }}<small>{{ qty(y.l.quantity, y.l.unit) }}@if (y.l.estRate) {, last price {{ rupees(y.l.estRate) }} with tax}</small></th>
            <td><input class="pj-input" type="number" inputmode="decimal" min="0.01" step="0.01" [name]="'r' + i" [attr.aria-label]="'Price of one ' + y.l.unit + ' of ' + y.l.name" [attr.aria-invalid]="tried() && !(y.rate! > 0)" [ngModel]="y.rate" (ngModelChange)="put(i, { rate: $event })" /></td>
            <td><input class="pj-input" type="number" inputmode="decimal" min="0" max="40" step="any" [name]="'g' + i" [attr.aria-label]="'GST on ' + y.l.name" [attr.aria-invalid]="tried() && !gstRight(y)" [ngModel]="y.gst" (ngModelChange)="put(i, { gst: $event })" /></td>
            <td>{{ y.rate ? rupees(lineOf(y)) : '–' }}</td></tr> }</tbody>
          <tfoot><tr><th scope="row" colspan="3">The whole offer</th><td><b>{{ priced() ? rupees(total()) : '–' }}</b></td></tr></tfoot></table>
        @if (tried() && !priced()) { <p class="uch-bad" role="alert">Give the price and the GST of every item</p> }
        @if (against(); as t) { <p class="inv-against" role="status">{{ t }}</p> }
        <div class="uch-form">
          <pj-field label="Date of the offer" [error]="tried() && (!f.quotedOn || f.quotedOn > today) ? 'Choose today or an earlier day' : ''"><input class="pj-input" type="date" name="quotedOn" [max]="today" [(ngModel)]="f.quotedOn" /></pj-field>
          <pj-field label="Holds until" [optional]="true" [error]="tried() && f.validUntil && f.validUntil < today ? 'This day is past' : ''"><input class="pj-input" type="date" name="validUntil" [min]="today" [(ngModel)]="f.validUntil" /></pj-field>
          <pj-field label="Delivers in (days)" [error]="tried() && !days() ? 'Enter 1 to 730 days' : ''"><input class="pj-input" type="number" inputmode="numeric" min="1" max="730" name="deliveryDays" [(ngModel)]="f.deliveryDays" /></pj-field>
          <pj-field label="Its number" [optional]="true"><input class="pj-input" name="reference" maxlength="80" autocomplete="off" [(ngModel)]="f.reference" /></pj-field>
        </div>
        <fieldset class="pj-choices"><legend>Does it meet what was asked for?</legend>
          <label class="pj-choice"><input type="radio" name="meets" value="yes" [(ngModel)]="f.meets" /><span>Yes</span></label>
          <label class="pj-choice"><input type="radio" name="meets" value="no" [(ngModel)]="f.meets" /><span>No<small class="pj-choice-help">It is kept for the record and not compared</small></span></label></fieldset>
        @if (f.meets === 'no') { <pj-field label="What it does not meet" [error]="tried() && f.refusal.trim().length < 5 ? 'Say what it does not meet' : ''"><textarea class="pj-input" rows="2" name="refusal" maxlength="500" [(ngModel)]="f.refusal"></textarea></pj-field> }
        <app-inv-papers label="Add the offer itself" [most]="1" [(papers)]="papers" (waiting)="sending.set($event)" />
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <button type="submit" hidden></button>
      </form>
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || sending()" [attr.aria-busy]="busy()" (click)="save()">Keep the offer</button><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)">Cancel</button></div>
    </pj-side-panel>
  `,
})
export class InvOfferComponent {
  readonly purchase = input.required<InvPurchase>();
  readonly open = input(false);
  readonly closed = output<{ text: string } | null>();
  private api = inject(InvService);
  readonly suppliers = signal<{ value: string; text: string }[]>([]);
  readonly lines = signal<OfferLine[]>([]);
  readonly papers = signal<InvPaper[]>([]);
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly sending = signal(false);
  readonly problem = signal('');
  readonly today = dayFrom(0);
  readonly qty = qty;
  readonly rupees = rupees;
  readonly lineOf = lineTotal;
  readonly priced = computed(() => this.lines().length > 0 && this.lines().every((y) => y.rate! > 0 && this.gstRight(y)));
  readonly total = computed(() => this.lines().reduce((s, y) => s + lineTotal(y), 0));
  /** Against the lowest offer so far, as soon as every price is there. */
  readonly against = computed(() => {
    const known = this.purchase().quotes.filter((q) => q.accepted).map((q) => q.total);
    if (!known.length || !this.priced()) return '';
    const gap = Math.round(100 * (this.total() - Math.min(...known))) / 100;
    return !gap ? 'The same as the lowest offer so far' : `${rupees(Math.abs(gap))} ${gap < 0 ? 'less' : 'more'} than the lowest offer so far`;
  });
  f = this.blank();

  constructor() {
    effect(() => { if (this.open()) untracked(() => this.start()); });
  }

  private blank() {
    return { who: 'known', vendorId: '', vendorName: '', maker: '', quotedOn: this.today, validUntil: '', deliveryDays: null as number | null, reference: '', meets: 'yes', refusal: '' };
  }

  private start(): void {
    this.f = this.blank();
    this.lines.set(this.purchase().lines.map((l) => ({ l, rate: null, gst: l.gstPercent })));
    this.papers.set([]);
    this.tried.set(false);
    this.problem.set('');
    suppliersFrom(this.api)().subscribe({ next: (all) => this.suppliers.set(all), error: (e) => this.problem.set(refusalText(e)) });
  }

  gstRight(y: OfferLine): boolean {
    return y.gst != null && y.gst >= 0 && y.gst <= 40;
  }

  days(): boolean {
    const n = Number(this.f.deliveryDays);
    return Number.isInteger(n) && n >= 1 && n <= 730;
  }

  put(i: number, v: Partial<OfferLine>): void {
    this.lines.update((all) => all.map((y, k) => (k === i ? { ...y, ...v } : y)));
  }

  save(): void {
    this.tried.set(true);
    this.problem.set('');
    const f = this.f, known = f.who === 'known', no = f.meets === 'no';
    const right = (known ? !!f.vendorId : f.vendorName.trim().length >= 3) && (!this.purchase().route.makers || !!f.maker.trim()) && this.priced() && !!f.quotedOn && f.quotedOn <= this.today && (!f.validUntil || f.validUntil >= this.today) && this.days() && (!no || f.refusal.trim().length >= 5);
    if (this.busy() || this.sending() || !right) return;
    this.busy.set(true);
    this.api.post<{ message: string }>(`/purchases/${encodeURIComponent(this.purchase().purchaseNo)}/quotes`, {
      vendorId: known ? f.vendorId : null, vendorName: known ? null : f.vendorName.trim(), maker: f.maker.trim() || null, reference: f.reference.trim() || null, quotedOn: f.quotedOn, validUntil: f.validUntil || null, deliveryDays: Number(f.deliveryDays),
      accepted: !no, refusal: no ? f.refusal.trim() : null, file: this.papers()[0]?.ref || null, lines: this.lines().map((y) => ({ lineNo: y.l.lineNo, rate: y.rate, gstPercent: y.gst })),
    }).subscribe({ next: (r) => { this.busy.set(false); this.closed.emit({ text: r.message }); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }
}
