import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvOptions, InvReceipt, InvReceiptLine } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { daysLate, receiptTag, sentBackAsk } from '../inv-buying';
import { InvPaper, InvPapersComponent } from '../parts/inv-papers.component';
import { reasonAsk } from '../inv-registers';
import { can, dayFrom, num, qty, rupees, sum, unitWord } from '../inv-utils';
import { InvStep } from './inv-purchase.component';

export interface InspectLine { l: InvReceiptLine; accepted: number | null; reason: string; lotNo: string; expiresOn: string; bin: string }

/** The most of a line that can be accepted: what was counted, less what was never ordered. */
export const mostOf = (l: Pick<InvReceiptLine, 'counted' | 'extra'>): number => sum(l.counted, -l.extra);
export function inspectProblem(x: InspectLine): string {
  const most = mostOf(x.l);
  if (x.accepted == null || x.accepted < 0 || x.accepted > most) return `Enter ${qty(most, x.l.unit)} or less`;
  if (x.accepted < most && x.reason.trim().length < 5) return `Say why ${qty(sum(most, -x.accepted), x.l.unit)} was not accepted`;
  return x.accepted > 0 && x.l.needsDate && !x.expiresOn ? 'Give the last day it can be used. It is on the pack' : '';
}

/** One delivery (SRS INV-FR-007): counted by one person, inspected by another, then stock. What is not accepted goes back. */
@Component({
  selector: 'app-inv-receipt',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, FormsModule, IconComponent, InvPapersComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('receipts')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All goods received</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this delivery" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.vendorName }}</h1><p>Challan {{ x.challanNo }}, came on {{ date(x.cameOn) }} <span class="pj-mono">{{ x.receiptNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag().tone">{{ tag().text }}</pj-tag>@if (x.state === 'COUNTED') { <span [class.uch-bad]="x.late">Inspect by {{ date(x.inspectBy) }}</span> }</div>
        @if (num(x.value)) { <div class="inv-item-now"><b>{{ rupees(x.value) }}</b><span>accepted, with tax</span></div> }
        <ol class="tpl-steps" aria-label="Where it stands">@for (s of steps(x); track s.name) { <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stopped]="s.state === 'stopped'" [attr.aria-current]="s.state === 'now' ? 'step' : null"><span>{{ s.name }}</span>@if (s.at) { <small>{{ date(s.at) }}</small> }</li> }</ol>
      </header>
      <form class="inv-item" (submit)="$event.preventDefault(); save()" novalidate>
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="ig-what"><h2 id="ig-what">{{ x.can.inspect ? 'Inspect each item' : 'What came' }}</h2>
            <ul class="inv-ins">@for (l of x.lines; track l.id; let i = $index) {
              <li><div class="inv-ins-top"><div><button type="button" class="pj-link inv-cell-name" (click)="navigate.emit('items/' + l.code)">{{ l.name }}</button>@if (l.spec) { <small>Has to meet: {{ l.spec }}</small> }@if (l.careNote) { <small class="inv-care"><app-icon name="ri-alert-line" [size]="14"></app-icon> {{ l.careNote }}</small> }</div>
                <dl><div><dt>Ordered</dt><dd>{{ qty(l.ordered, l.unit) }}</dd></div><div><dt>Challan</dt><dd>{{ qty(l.challan, l.unit) }}</dd></div><div><dt>Counted</dt><dd>{{ qty(l.counted, l.unit) }}</dd></div>@if (x.state === 'INSPECTED') { <div class="good"><dt>Accepted</dt><dd>{{ qty(l.accepted, l.unit) }}</dd></div> }</dl></div>
                @if (l.short > 0) { <p class="inv-says">{{ qty(l.short, l.unit) }} less than the challan says</p> }
                @if (l.extra > 0) { <p class="inv-says">{{ qty(l.extra, l.unit) }} more than was ordered, to go back</p> }
                @if (x.can.inspect && form[i]; as f) {
                  <div class="inv-ins-form">
                    <label><span>Accepted ({{ unitWord(l.unit, f.accepted) }})</span><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [max]="most(l)" [name]="'a' + i" [(ngModel)]="f.accepted" /></label>
                    @if (f.accepted != null && f.accepted < most(l)) { <label class="wide"><span>Why the rest is not</span><input class="pj-input" maxlength="300" placeholder="Such as cracked, wrong size" [name]="'r' + i" [(ngModel)]="f.reason" /></label> }
                    @if (l.needsDate) { <label><span>Last day to use it</span><input class="pj-input" type="date" [min]="today" [name]="'e' + i" [(ngModel)]="f.expiresOn" /></label> }
                    <label><span>Lot number</span><input class="pj-input" maxlength="40" autocomplete="off" [name]="'l' + i" [(ngModel)]="f.lotNo" /></label>
                    @if (bins().length) { <label><span>Shelf</span><select class="pj-input" [name]="'b' + i" [(ngModel)]="f.bin"><option value="">None</option>@for (b of bins(); track b.code) { <option [value]="b.code">{{ b.code }}@if (b.name) {, {{ b.name }}}</option> }</select></label> }
                  </div>
                  @if (tried() && wrong(f); as t) { <p class="uch-bad" role="alert">{{ t }}</p> }
                } @else if (x.state === 'INSPECTED') {
                  @if (l.rejected > 0) { <p class="uch-bad">{{ qty(l.rejected, l.unit) }} not accepted: {{ l.reason }}</p> }
                  <small>{{ kept(l) }}</small>
                }</li> }</ul></section>
          @if (x.papers.length) { <section class="uch-card" aria-labelledby="ig-pap"><h2 id="ig-pap">Photos and papers</h2><app-uch-papers [papers]="x.papers" /></section> }
        </div>
        <div class="uch-side tpl-case-do inv-act">
          @if (x.can.inspect) {
            <section class="uch-card tpl-do inv-do" aria-labelledby="ig-do"><h2 id="ig-do">How it was checked</h2>
              <fieldset class="pj-choices"><legend class="pj-sr-only">How it was checked</legend>
                <label class="pj-choice"><input type="radio" name="how" value="LOOKED" [(ngModel)]="how" /><span>Looked at and measured here</span></label>
                <label class="pj-choice"><input type="radio" name="how" value="TESTED" [(ngModel)]="how" /><span>Tested by a laboratory</span></label></fieldset>
              @if (how === 'TESTED') { <pj-field label="Laboratory" [error]="tried() && !lab.trim() ? 'Enter its name' : ''"><input class="pj-input" name="lab" maxlength="150" [(ngModel)]="lab" /></pj-field><pj-field label="Number of its report" [error]="tried() && !report.trim() ? 'Enter the number' : ''"><input class="pj-input" name="report" maxlength="80" [(ngModel)]="report" /></pj-field> }
              <pj-field label="Note" [optional]="true"><textarea class="pj-input" rows="2" name="note" maxlength="500" [(ngModel)]="note"></textarea></pj-field>
              <app-inv-papers [(papers)]="papers" (waiting)="sending.set($event)" />
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
              <div class="tpl-act"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || sending()" [attr.aria-busy]="busy()">Take into stock</button></div>
              <p class="ptx-muted inv-after">What you accept becomes stock at the order’s price. Requests that wait for it are served first.</p></section>
          } @else {
            <section class="uch-card" aria-labelledby="ig-now"><h2 id="ig-now">Where it stands</h2><p>{{ standing(x) }}</p>
              @if (x.can.sendBack) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(sent(x.receiptNo))">Record that it went back</button> }</section>
          }
          @if (num(x.penalty)) { <section class="uch-card inv-late" aria-labelledby="ig-late"><h2 id="ig-late">{{ late(x.lateDays) }}</h2><p><b>{{ rupees(x.penalty) }}</b> is taken from the bill: {{ x.percentAWeek }}% for each week, {{ x.mostPercent }}% at the most.</p></section> }
          <section class="uch-card" aria-labelledby="ig-a"><h2 id="ig-a">The delivery</h2><pj-summary-list [rows]="facts()" /><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('orders/' + x.orderNo)">Open the order</button></section>
          @if (x.can.cancel) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(callOff())">Counted by mistake? Call it off</button> }
          <section class="uch-card" aria-labelledby="ig-hist"><h2 id="ig-hist">What happened</h2><app-uch-history [rows]="x.history" /></section>
        </div>
      </form>
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvReceiptComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly r = signal<InvReceipt | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly problem = signal('');
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly sending = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly bins = signal<{ code: string; name: string | null }[]>([]);
  readonly papers = signal<InvPaper[]>([]);
  readonly path = computed(() => `/receipts/${encodeURIComponent(this.no())}`);
  readonly today = dayFrom(0);
  readonly num = num;
  readonly qty = qty;
  readonly rupees = rupees;
  readonly unitWord = unitWord;
  readonly date = dateText;
  readonly most = mostOf;
  readonly wrong = inspectProblem;
  readonly late = daysLate;
  readonly sent = sentBackAsk;
  readonly tag = computed(() => {
    const x = this.r()!;
    if (x.state === 'INSPECTED' && !this.toGoBack(x) && (!can(this.o(), 'value.view') || !num(x.value))) return { tone: 'done' as const, text: num(x.value) || this.anyAccepted(x) ? 'In stock' : 'Nothing accepted' };
    return receiptTag({ ...x, toGoBack: this.toGoBack(x) });
  });
  readonly facts = computed<PjSummaryRow[]>(() => {
    const x = this.r()!, out: PjSummaryRow[] = [], add = (label: string, value: any, mono = false) => value && out.push({ label, value: String(value), mono });
    add('Order', x.orderNo, true); add('Kept at', x.storeName); add('Date on the challan', dateText(x.challanOn)); add('Vehicle', x.vehicleNo, true); add('Counted by', x.receivedBy); add('Inspected by', x.inspectedBy); add('Checked', x.how && (x.how === 'TESTED' ? `Tested, ${x.labName}, report ${x.labReport}` : 'Looked at and measured')); add('Note', x.note);
    add('Tax in it', num(x.gst) && rupees(x.gst)); add('Bill', x.bill && `${x.bill.billNo}, ${x.bill.statusText.toLowerCase()}`); add('Sent back on', x.sentBackOn && dateText(x.sentBackOn)); add('How it went back', x.sentBackNote);
    return out;
  });
  form: InspectLine[] = [];
  how: 'LOOKED' | 'TESTED' = 'LOOKED';
  lab = '';
  report = '';
  note = '';

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvReceipt>(this.path()).subscribe({ next: (x) => this.show(x), error: () => this.failed.set(!this.r()) });
  }

  private show(x: InvReceipt): void {
    this.form = x.can.inspect ? x.lines.map((l) => ({ l, accepted: mostOf(l), reason: '', lotNo: l.lotNo || '', expiresOn: l.expiresOn || '', bin: l.bin || '' })) : [];
    this.r.set(x);
    this.tried.set(false);
    this.problem.set('');
    if (x.can.inspect) this.api.get<{ bins?: { code: string; name: string | null; isActive: boolean }[] }>(`/stores/${encodeURIComponent(x.store)}`).subscribe({ next: (s) => this.bins.set((s.bins || []).filter((b) => b.isActive)), error: () => this.bins.set([]) });
  }

  steps(x: InvReceipt): InvStep[] {
    const inspected = x.state === 'INSPECTED', off = x.state === 'CANCELLED', sees = can(this.o(), 'value.view') && !!num(x.value) && (!!x.bill || x.toBill), passed = x.bill?.status === 'PASSED';
    return [{ name: 'Counted', state: 'done', at: x.receivedAt }, { name: 'Inspected', state: inspected ? 'done' : off ? 'stopped' : 'now', at: x.inspectedAt }, { name: 'In stock', state: inspected && this.anyAccepted(x) ? 'done' : 'next' }, ...(sees ? [{ name: 'Bill passed', state: passed ? 'done' : 'now' } as InvStep] : [])];
  }

  anyAccepted(x: InvReceipt): boolean {
    return x.lines.some((l) => l.accepted > 0);
  }

  toGoBack(x: InvReceipt): boolean {
    return x.state === 'INSPECTED' && !x.sentBackOn && x.lines.some((l) => l.rejected > 0 || l.extra > 0);
  }

  kept(l: InvReceiptLine): string {
    return [l.accepted > 0 ? (l.bin ? `On shelf ${l.bin}` : 'No shelf named') : '', l.lotNo ? `lot ${l.lotNo}` : '', l.expiresOn ? `use by ${dateText(l.expiresOn)}` : '', num(l.value) ? rupees(l.value) : ''].filter(Boolean).join(', ');
  }

  standing(x: InvReceipt): string {
    if (x.state === 'CANCELLED') return `It was called off. ${x.cancelReason || ''}`;
    if (x.state === 'COUNTED') return 'Counted, and not stock yet. Someone other than the person who counted it inspects it.';
    if (this.toGoBack(x)) return 'What was not accepted has to go back to the supplier.';
    if (!this.anyAccepted(x)) return 'Nothing of it was accepted.';
    if (!can(this.o(), 'value.view')) return 'It is in stock.';
    if (!x.bill && !x.toBill) return 'It is in stock.';
    return x.bill ? `It is in stock, and bill ${x.bill.billNo} pays for it.` : 'It is in stock. The accountant can pay the supplier’s bill for exactly what was accepted.';
  }

  callOff(): Ask {
    return reasonAsk('Call off this count', `${this.path()}/cancel`, 'Call it off', 'The goods can then be counted in again.');
  }

  save(): void {
    const x = this.r()!;
    this.tried.set(true);
    this.problem.set('');
    if (this.busy() || this.sending() || !x.can.inspect) return;
    if (this.form.some((f) => inspectProblem(f))) { this.problem.set('Look at the items marked on the left'); return; }
    if (this.how === 'TESTED' && !(this.lab.trim() && this.report.trim())) return;
    this.busy.set(true);
    this.api.post<{ message: string }>(`${this.path()}/inspect`, {
      how: this.how, labName: this.how === 'TESTED' ? this.lab.trim() : null, labReport: this.how === 'TESTED' ? this.report.trim() : null, note: this.note.trim() || null, papers: this.papers().map((p) => p.ref),
      lines: this.form.map((f) => ({ lineId: f.l.id, accepted: f.accepted, reason: f.accepted! < mostOf(f.l) ? f.reason.trim() : null, lotNo: f.lotNo.trim() || null, expiresOn: f.expiresOn || null, bin: f.bin || null })),
    }).subscribe({ next: (r) => { this.busy.set(false); this.answered({ text: r.message }); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
