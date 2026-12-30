import { Component, computed, signal } from '@angular/core';
import { InvDisposal, InvDisposalLine, InvDisposalSetup } from '../../../core/models/inv.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { AskDialogComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { boardAsk, disposalTag, leftAsk, soldAsk } from '../inv-care';
import { reasonAsk } from '../inv-registers';
import { InvStep } from './inv-purchase.component';
import { InvRecord } from './inv-record';

/** One disposal (SRS INV-FR-015): proposed, decided by a board, sold or handed to a recycler, and only then off the books. */
@Component({
  selector: 'app-inv-disposal',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('disposals')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All disposals</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this proposal" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.title }}</h1><p>{{ x.whyText }}, {{ x.wayText.toLowerCase() }} <span class="pj-mono">{{ x.disposalNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag></div>
        <div class="inv-item-now"><b>{{ rupees(x.amount ?? x.bookValue) }}</b><span>{{ x.amount != null ? (x.state === 'DONE' ? 'earned' : 'offered') : 'in the books' }}</span></div>
        <ol class="tpl-steps" aria-label="Where it stands">@for (s of steps(x); track s.name) { <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stopped]="s.state === 'stopped'" [attr.aria-current]="s.state === 'now' ? 'step' : null"><span>{{ s.name }}</span>@if (s.at) { <small>{{ date(s.at) }}</small> }</li> }</ol>
      </header>
      <div class="inv-item">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="dp-what"><h2 id="dp-what">What goes</h2><p class="inv-say">{{ x.reason }}</p>
            <ul class="inv-gone">@for (l of x.items; track l.lineNo) {
              <li><div><button type="button" class="pj-row-link" [disabled]="!link(l)" (click)="navigate.emit(link(l))">{{ l.name }}</button><small>{{ about(l) }}</small></div>
                <dl><div><dt>In the books</dt><dd>{{ rupees(l.cost ?? l.bookValue) }}</dd></div>@if (l.soldFor != null) { <div class="good"><dt>Sold for</dt><dd>{{ rupees(l.soldFor) }}</dd></div> } @else if (x.way !== 'DESTROY') { <div><dt>At least</dt><dd>{{ rupees(l.reserve) }}</dd></div> }</dl></li> }</ul>
            <p class="inv-total"><span>{{ x.amount != null ? 'Sold for' : x.way === 'DESTROY' ? 'Taken off the books' : 'At least' }}</span> <b>{{ rupees(x.amount ?? (x.way === 'DESTROY' ? x.bookValue : x.reserve)) }}</b></p></section>
          @if (x.board.length) { <section class="uch-card" aria-labelledby="dp-board"><h2 id="dp-board">The board</h2><p class="inv-say">Met on {{ date(x.metOn) }}@if (x.decideNote) {. {{ x.decideNote }}}</p><ul class="inv-members">@for (m of x.board; track $index) { <li><b>{{ m.name }}</b><small>{{ m.post }}</small></li> }</ul></section> }
          @if (x.papers.length) { <section class="uch-card" aria-labelledby="dp-pap"><h2 id="dp-pap">Photos and papers</h2><app-uch-papers [papers]="x.papers" /></section> }
        </div>
        <div class="uch-side tpl-case-do">
          <section class="uch-card inv-do" [class.tpl-do]="x.may.decide || x.may.sell || x.may.leave" aria-labelledby="dp-do"><h2 id="dp-do">Where it stands</h2><p>{{ standing(x) }}</p>
            @if (x.may.leave) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(left(x))">{{ x.way === 'DESTROY' ? 'It was destroyed' : 'It has left the store' }}</button> }
            @if (x.may.sell) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(sold(x))">Record the sale</button> }
            @if (x.may.decide && setup()) { <button type="button" class="pj-btn" [class.pj-btn-main]="x.state === 'ASKED'" [class.pj-btn-secondary]="x.state !== 'ASKED'" (click)="asking.set(board(x, setup()!.boardMembers))">{{ x.state === 'ASKED' ? 'Record the board’s decision' : 'The board decides again' }}</button> }
            @if (x.may.stop) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(stop())">Stop it</button> }</section>
          <section class="uch-card" aria-labelledby="dp-a"><h2 id="dp-a">About it</h2><pj-summary-list [rows]="facts()" /></section>
          @if (x.history.length) { <section class="uch-card" aria-labelledby="dp-h"><h2 id="dp-h">What happened</h2><app-uch-history [rows]="x.history" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvDisposalComponent extends InvRecord<InvDisposal> {
  protected readonly list = 'disposals';
  readonly setup = signal<InvDisposalSetup | null>(null);
  readonly tag = disposalTag;
  readonly board = boardAsk;
  readonly sold = soldAsk;
  readonly left = leftAsk;
  readonly facts = computed(() => {
    const x = this.r()!;
    return this.rows(['Proposed by', `${x.askedBy}, ${this.date(x.askedAt)}`], ['Decided by', x.decidedBy && `${x.decidedBy}, ${this.date(x.decidedAt)}`], [x.way === 'RECYCLER' ? 'Recycler' : 'Buyer', x.buyer], [x.way === 'RECYCLER' ? 'Agreement' : 'Auction number', x.saleRef, true],
      ['Its authorisation', x.buyerPermit && `${x.buyerPermit}, until ${this.date(x.permitUntil)}`], ['Sold on', x.soldOn && this.date(x.soldOn)], ['Paid', x.paidRef && `${this.date(x.paidOn)}, receipt ${x.paidRef}`], [x.way === 'DESTROY' ? 'Destroyed on' : 'Left on', x.leftOn && this.date(x.leftOn)], ['Vehicle', x.vehicleNo, true],
      ['Certificate', x.certificateNo, true], ['Voucher in Finance', x.voucher?.no, true]);
  });

  protected override opened(x: InvDisposal): void {
    if (x.may.decide && !this.setup()) this.api.get<InvDisposalSetup>('/disposals/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.failed.set(true) });
  }

  steps(x: InvDisposal): InvStep[] {
    const first: InvStep = { name: 'Proposed', state: 'done', at: x.askedAt };
    if (x.state === 'REFUSED') return [first, { name: 'Refused', state: 'stopped', at: x.decidedAt }];
    if (x.state === 'STOPPED') return [first, ...(x.metOn ? [{ name: 'Approved', state: 'done', at: x.metOn } as InvStep] : []), { name: 'Stopped', state: 'stopped' }];
    const at = ['ASKED', 'APPROVED', 'SOLD', 'DONE'].indexOf(x.state), burnt = x.way === 'DESTROY';
    return [first, { name: 'Board approved', state: at > 0 ? 'done' : 'now', at: x.metOn }, ...(burnt ? [] : [{ name: 'Sold', state: at > 1 ? 'done' : at === 1 ? 'now' : 'next', at: x.soldOn } as InvStep]), { name: burnt ? 'Destroyed' : 'Taken away', state: at === 3 ? 'done' : at === 2 || (burnt && at === 1) ? 'now' : 'next', at: x.leftOn }];
  }

  standing(x: InvDisposal): string {
    switch (x.state) {
      case 'ASKED': return x.may.decide ? 'It waits for the board. What is on it is set apart until then.' : 'It waits for the board, which the Commissioner calls. What is on it is set apart until then.';
      case 'APPROVED': return x.way === 'DESTROY' ? 'The board agreed. Have it destroyed safely, then record the certificate.' : x.way === 'RECYCLER' ? 'The board agreed. Hand it to an authorised recycler, then record the sale.' : 'The board agreed. Put it up on the auction site, then record the result here.';
      case 'SOLD': return `${x.buyer} takes it once ${this.rupees(x.amount)} is paid.`;
      case 'DONE': return this.num(x.amount) ? `It has left the store. ${this.rupees(x.amount)} went to Finance.` : 'It has left the store and the books.';
      case 'REFUSED': return `The board refused it. ${x.decideNote || ''}`;
      default: return `It was stopped. ${x.stopReason || ''}`;
    }
  }

  about(l: InvDisposalLine): string {
    return [l.quantity !== 1 || l.kind === 'STOCK' ? this.qty(l.quantity, l.unit) : '', l.place, l.lotNo ? `lot ${l.lotNo}` : '', l.expiresOn ? `last day ${this.date(l.expiresOn)}` : ''].filter(Boolean).join(', ');
  }

  link(l: InvDisposalLine): string {
    return l.kind === 'STOCK' ? `items/${l.no}` : l.kind === 'TOOL' ? `tools/${l.no}` : '';
  }

  stop() {
    return reasonAsk('Stop this disposal', `${this.path}/stop`, 'Stop it', 'What is on it goes back to where it was.');
  }
}
