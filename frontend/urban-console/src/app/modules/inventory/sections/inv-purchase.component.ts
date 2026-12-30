import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvOffer, InvOptions, InvPurchase } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { chooseAsk, fewAsk, minutesAsk, orderAsk, purchaseTag, routeAsk, splitAsk } from '../inv-buying';
import { InvOfferComponent } from '../dialogs/inv-offer.component';
import { InvOffersComponent } from '../parts/inv-offers.component';
import { reasonAsk } from '../inv-registers';
import { qty, roughly, rupees } from '../inv-utils';

export interface InvStep { name: string; state: 'done' | 'now' | 'next' | 'stopped'; at?: string | null }

/** Where a purchase stands, from the list being made to the goods being here. */
export function purchaseSteps(x: Pick<InvPurchase, 'state' | 'askedAt' | 'sentAt' | 'decidedAt' | 'orders'>): InvStep[] {
  const over = x.orders.length > 0 && x.orders.every((o) => o.state === 'DONE' || o.state === 'CLOSED');
  const at = { DRAFT: 0, ASKED: 1, APPROVED: 2, ORDERED: over ? 4 : 3, REFUSED: 1, CANCELLED: x.decidedAt ? 2 : x.sentAt ? 1 : 0 }[x.state], stopped = x.state === 'REFUSED' || x.state === 'CANCELLED';
  return ['Prepared', 'Approved', 'Ordered', 'Received'].map((name, i) => ({ name, state: i < at ? 'done' : i > at ? 'next' : stopped ? 'stopped' : 'now', at: i < at ? [x.sentAt, x.decidedAt, null, null][i] : null }));
}

/** One purchase (SRS INV-FR-005): how the rules say it is bought and why, the offers side by side, what is still missing, and the decision. */
@Component({
  selector: 'app-inv-purchase',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, FormsModule, IconComponent, InvOfferComponent, InvOffersComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('purchases')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All purchases</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (bad(); as t) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="bad.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this purchase" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.title }}</h1><p>{{ x.storeName }} <span class="pj-mono">{{ x.purchaseNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag><span>Needed by {{ date(x.neededBy) }}</span></div>
        <div class="inv-item-now"><b>{{ x.value == null ? roughly(x.estValue) : rupees(x.value) }}</b><span>{{ x.value == null ? 'about, at the last prices' : 'with tax' }}</span></div>
        <ol class="tpl-steps" [attr.aria-label]="stepLine(x)">@for (s of steps(x); track s.name) { <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stopped]="s.state === 'stopped'" [attr.aria-current]="s.state === 'now' ? 'step' : null"><span>{{ s.name }}</span>@if (s.at) { <small>{{ date(s.at) }}</small> }</li> }</ol>
      </header>
      @if (x.split; as s) {
        <section class="inv-split" [class.said]="x.route.splitReason" aria-labelledby="ip-split"><app-icon name="ri-alert-line" [size]="22"></app-icon>
          <div><h2 id="ip-split">This looks like one purchase in parts</h2>
            <p>The same items were bought in the last {{ s.days }} days. Together they come to <b>{{ rupees(s.total) }}</b>, for which the rules ask: {{ s.route }}.</p>
            <ul>@for (w of s.with; track w.purchaseNo) { <li><button type="button" class="pj-link" (click)="navigate.emit('purchases/' + w.purchaseNo)">{{ w.title }}</button>, {{ rupees(w.value) }}, {{ date(w.on) }}</li> }</ul>
            @if (x.route.splitReason) { <p class="uch-why"><b>Why it is separate:</b> {{ x.route.splitReason }}</p> }</div>
          @if (x.can.change) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(split(x))">{{ x.route.splitReason ? 'Change the reason' : 'Say why it is separate' }}</button> }</section>
      }
      <div class="inv-item inv-wide">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="ip-off"><div class="uch-block-head"><h2 id="ip-off">Offers</h2>@if (x.can.change) { <button type="button" class="pj-btn pj-btn-secondary" (click)="offering.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add an offer</button> }</div>
            @if (x.quotes.length) { <p class="ptx-muted">Prices are for one, with tax, so they can be compared.</p><app-inv-offers [x]="x" (choose)="pick(x, $event)" (remove)="taking.set($event)" />
              @if (x.choiceReason) { <p class="uch-why"><b>Why not the lowest:</b> {{ x.choiceReason }}</p> }
              @if (x.route.fewQuotesReason) { <p class="uch-why"><b>Why fewer offers:</b> {{ x.route.fewQuotesReason }}</p> }
            } @else { <pj-empty-state icon="ri-scales-3-line" heading="No offers yet" [text]="x.route.quotes > 1 ? 'This route compares at least ' + x.route.quotes + '.' : 'Add what the supplier asks for it.'" /> }</section>
          <section class="uch-card" aria-labelledby="ip-what"><div class="uch-block-head"><h2 id="ip-what">What is bought</h2>@if (x.can.change) { <button type="button" class="pj-link" (click)="navigate.emit('buy?change=' + x.purchaseNo)">Change the list</button> }</div>
            <ul class="uch-lines">@for (l of x.lines; track l.lineNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('items/' + l.code)">{{ l.name }}</button>@if (l.spec) { <small>{{ l.spec }}</small> }<small>{{ l.estRate ? 'Last price ' + rupees(l.estRate) + ' for one ' + l.unit : 'No price known before' }}</small></div><span>{{ qty(l.quantity, l.unit) }}</span></li> }</ul>
            <p class="uch-why">{{ x.reason }}</p></section>
          @if (x.route.minutes || x.minutes) {
            <section class="uch-card" aria-labelledby="ip-min"><div class="uch-block-head"><h2 id="ip-min">The purchase committee</h2>@if (x.can.change) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(minutes(x))">{{ x.minutes ? 'Correct the minutes' : 'Record the minutes' }}</button> }</div>
              @if (x.minutes; as m) { <p>{{ m.text }}</p><p class="ptx-muted">Met on {{ date(m.metOn) }}</p><ul class="inv-members">@for (p of m.members; track $index) { <li><b>{{ p.name }}</b><small>{{ p.post }}</small></li> }</ul> } @else { <p class="ptx-muted">Nothing recorded yet. At least {{ x.committeeMembers }} members take part.</p> }</section>
          }
          @if (x.papers.length) { <section class="uch-card" aria-labelledby="ip-pap"><h2 id="ip-pap">Papers</h2><app-uch-papers [papers]="x.papers" /></section> }
        </div>
        <div class="uch-side tpl-case-do inv-act">
          @if (x.can.decide) {
            <form class="uch-card tpl-do inv-do" aria-labelledby="ip-do" (submit)="$event.preventDefault(); decide('yes')" novalidate><h2 id="ip-do">Your decision</h2>
              @if (short(x); as s) { <p class="uch-bad">The budget is short by {{ rupees(s) }}.</p><pj-field label="Why it should still be bought" [error]="overError()"><textarea class="pj-input" rows="2" name="over" [(ngModel)]="over"></textarea></pj-field> }
              <pj-field label="Note" [optional]="true" hint="Needed to send it back or refuse it" [error]="noteError()"><textarea class="pj-input" rows="2" name="note" [(ngModel)]="note"></textarea></pj-field>
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
              <div class="tpl-act"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Approve</button></div>
              <div class="inv-two"><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="decide('back')">Send back</button><button type="button" class="pj-btn pj-btn-danger" [disabled]="busy()" (click)="decide('no')">Refuse</button></div></form>
          } @else if (x.can.change && x.missing.length) {
            <section class="uch-card tpl-do" aria-labelledby="ip-miss"><h2 id="ip-miss">Before it can be approved</h2>
              <ul class="inv-missing">@for (m of x.missing; track $index) { <li><app-icon name="ri-checkbox-blank-circle-line" [size]="18"></app-icon><div><span>{{ m.text }}</span>@if (fix(x, m); as f) { <button type="button" class="pj-link" (click)="f.ask ? asking.set(f.ask()) : offering.set(true)">{{ f.text }}</button> }</div></li> }</ul></section>
          } @else if (x.can.send) {
            <section class="uch-card tpl-do" aria-labelledby="ip-send"><h2 id="ip-send">Ready to be approved</h2><p>Everything the rules ask for is here. {{ x.needs === 'COMMISSIONER' ? 'The Commissioner decides.' : 'Another stores officer or the Commissioner decides.' }}</p>
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }<button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="send('send', {})">Send for approval</button></section>
          } @else if (x.can.order) {
            <section class="uch-card tpl-do" aria-labelledby="ip-ord"><h2 id="ip-ord">Place the order</h2><p>Approved@if (x.decidedBy) { by {{ x.decidedBy }}}. The offer of {{ chosen(x)?.vendorName }} is taken.</p><button type="button" class="pj-btn pj-btn-main" (click)="asking.set(order(x, api))">Place the order</button></section>
          } @else {
            <section class="uch-card" aria-labelledby="ip-now"><h2 id="ip-now">Where it stands</h2><p>{{ standing(x) }}</p>@for (p of x.orders; track p.orderNo) { <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('orders/' + p.orderNo)">Open the order</button> }</section>
          }
          @if (x.decideNote) { <p class="uch-card uch-why">{{ x.decidedBy }}: {{ x.decideNote }}</p> }
          <section class="uch-card" aria-labelledby="ip-route"><h2 id="ip-route">How it is bought</h2><p class="inv-route"><b>{{ x.route.name }}</b><span>{{ x.route.why }}</span></p>
            @if (x.route.code !== x.route.proposed) { <p class="uch-why"><b>The rules proposed {{ x.route.proposedName }}.</b> {{ x.route.reason || 'No reason given yet' }}</p> }
            @if (x.route.reference) { <p>Tender or bid number <b class="pj-mono">{{ x.route.reference }}</b></p> }<p class="ptx-muted">{{ x.route.basis }}</p>
            @if (x.can.change) { <button type="button" class="pj-link" (click)="asking.set(route(x))">Change the route</button> }</section>
          @if (x.budget; as b) {
            <section class="uch-card" aria-labelledby="ip-bud"><h2 id="ip-bud">The budget</h2>
              @if (b.problem) { <p class="uch-bad">{{ b.problem }}</p> } @else { <p class="ptx-muted">{{ b.account }}, {{ b.function }}, {{ b.year }}</p>
                <span class="inv-budget" [class.over]="b.short" role="img" [attr.aria-label]="budgetLine(b)"><i [style.width.%]="share(b.used, b.budget)"></i><i class="new" [style.width.%]="share(b.wanted || 0, b.budget)"></i></span>
                <p [class.uch-bad]="b.short">{{ budgetLine(b) }}</p> }</section>
          }
          @if (x.requests.length) { <section class="uch-card" aria-labelledby="ip-req"><h2 id="ip-req">Who waits for it</h2><ul class="uch-lines">@for (q of x.requests; track q.requestNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('requests/' + q.requestNo)">{{ q.job }}</button><small>Needed by {{ date(q.neededBy) }}</small></div></li> }</ul></section> }
          @if (x.can.cancel) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(callOff())">Call off this purchase</button> }
          <section class="uch-card" aria-labelledby="ip-hist"><h2 id="ip-hist">What happened</h2><app-uch-history [rows]="x.history" /></section>
        </div>
      </div>
      <app-inv-offer [purchase]="x" [open]="offering()" (closed)="offering.set(false); answered($event)" />
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
    <pj-confirm-dialog [open]="!!taking()" [heading]="'Take out the offer of ' + (taking()?.vendorName || '')" confirmLabel="Take it out" (confirm)="takeOut()" (cancel)="taking.set(null)">It is no longer compared. What happened stays in the history.</pj-confirm-dialog>
  `,
})
export class InvPurchaseComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly r = signal<InvPurchase | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly bad = signal('');
  readonly problem = signal('');
  readonly noteError = signal('');
  readonly overError = signal('');
  readonly busy = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly offering = signal(false);
  readonly taking = signal<InvOffer | null>(null);
  readonly path = computed(() => `/purchases/${encodeURIComponent(this.no())}`);
  readonly qty = qty;
  readonly rupees = rupees;
  readonly roughly = roughly;
  readonly plural = plural;
  readonly date = dateText;
  readonly tag = purchaseTag;
  readonly steps = purchaseSteps;
  readonly route = routeAsk;
  readonly split = splitAsk;
  readonly minutes = minutesAsk;
  readonly order = orderAsk;
  note = '';
  over = '';

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvPurchase>(this.path()).subscribe({ next: (x) => { this.r.set(x); this.problem.set(''); this.note = ''; this.over = x.overBudgetReason || ''; }, error: () => this.failed.set(!this.r()) });
  }

  stepLine(x: InvPurchase): string {
    const s = purchaseSteps(x), i = s.findIndex((y) => y.state === 'now' || y.state === 'stopped');
    return i < 0 ? 'All steps are done' : `Step ${i + 1} of ${s.length}: ${s[i].name}`;
  }

  chosen(x: InvPurchase): InvOffer | undefined {
    return x.quotes.find((q) => q.chosen);
  }

  short(x: InvPurchase): number {
    return x.budget?.short || 0;
  }

  share(v: number, of: number): number {
    return of > 0 ? Math.min(100, (100 * v) / of) : v > 0 ? 100 : 0;
  }

  budgetLine(b: NonNullable<InvPurchase['budget']>): string {
    if (b.short) return `Short by ${rupees(b.short)}: ${rupees(b.free)} is free and this takes ${rupees(b.wanted)}`;
    return this.r()!.state === 'ORDERED' ? `${rupees(b.free)} is free, after this order` : `${rupees(b.free)} is free, and this takes ${rupees(b.wanted)}`;
  }

  standing(x: InvPurchase): string {
    switch (x.state) {
      case 'DRAFT': return 'The stores officer is preparing it.';
      case 'ASKED': return `Waiting for ${x.needs === 'COMMISSIONER' ? 'the Commissioner' : 'another stores officer, or the Commissioner,'} to decide.`;
      case 'APPROVED': return 'Approved. The stores officer places the order.';
      case 'ORDERED': return `Ordered from ${this.chosen(x)?.vendorName || 'the supplier'}.`;
      case 'REFUSED': return 'It was refused.';
      default: return 'It was called off.';
    }
  }

  /** The form that settles what is missing. */
  fix(x: InvPurchase, m: InvPurchase['missing'][number]): { text: string; ask?: () => Ask } | null {
    if (m.where === 'route') return { text: 'Do it now', ask: () => routeAsk(x) };
    if (m.where === 'minutes') return { text: 'Record the minutes', ask: () => minutesAsk(x) };
    if (m.where === 'split') return { text: 'Say why', ask: () => splitAsk(x) };
    if (m.where === 'offers' && /fewer/.test(m.text)) return { text: 'Say why there are fewer', ask: () => fewAsk(x) };
    return m.where === 'offers' && !/^Choose/.test(m.text) ? { text: 'Add an offer' } : null;
  }

  callOff(): Ask {
    return reasonAsk('Call off this purchase', `${this.path()}/cancel`, 'Call it off', 'Requests that wait for it go back to the list of what is to be bought.');
  }

  /** The lowest is chosen at once; any other needs its reason. */
  pick(x: InvPurchase, q: InvOffer): void {
    if (q.over) this.asking.set(chooseAsk(x, q));
    else this.send('choose', { quoteId: q.id }, true);
  }

  takeOut(): void {
    const q = this.taking();
    this.taking.set(null);
    if (q) this.api.delete<{ message: string }>(`${this.path()}/quotes/${encodeURIComponent(q.id)}`).subscribe({ next: (r) => this.answered({ text: r.message }), error: (e) => this.bad.set(refusalText(e)) });
  }

  decide(how: 'yes' | 'back' | 'no'): void {
    const x = this.r()!, note = this.note.trim(), over = this.over.trim();
    this.noteError.set(how !== 'yes' && note.length < 5 ? (how === 'back' ? 'Say what to correct' : 'Say why it is refused') : '');
    this.overError.set(how === 'yes' && this.short(x) && over.length < 10 ? 'Say why it should still be bought' : '');
    if (this.noteError() || this.overError()) return;
    this.send('decide', { approve: how === 'yes', sendBack: how === 'back', note: note || null, overBudgetReason: how === 'yes' && this.short(x) ? over : null });
  }

  /** `above`: what goes wrong is said at the top, when the button is not beside a form. */
  send(step: string, body: any, above = false): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.problem.set('');
    this.bad.set('');
    this.api.post<{ message: string }>(`${this.path()}/${step}`, body).subscribe({
      next: (r) => { this.busy.set(false); this.answered({ text: r.message }); }, error: (e) => { this.busy.set(false); (above ? this.bad : this.problem).set(refusalText(e)); },
    });
  }

  answered(r: { text: string; answer?: any } | null): void {
    this.asking.set(null);
    if (!r) return;
    if (r.answer?.orderNo) { this.navigate.emit(`orders/${r.answer.orderNo}`); return; }
    this.done.set(r.text);
    this.load();
  }
}
