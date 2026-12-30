import { Component, computed, signal } from '@angular/core';
import { InvTool, InvToolLoan } from '../../../core/models/inv.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { lendAsk, recoverAsk, repairedAsk, toolBackAsk, toolLabel, toolLostAsk, toolTag, unnumberAsk } from '../inv-care';
import { InvSheetsComponent } from '../parts/inv-sheets.component';
import { InvRecord } from './inv-record';

/** One tool (SRS INV-FR-016): who has it, since when, who had it before, and what is owed if it was lost. */
@Component({
  selector: 'app-inv-tool',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, InvSheetsComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('tools')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All tools</button>
    <app-inv-sheets #sheets />
    @if (refused(); as t) { <p class="ptx-alert error" role="alert">{{ t }}</p> }
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this tool" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>@if (x.serialNo) {Maker’s number {{ x.serialNo }} }<span class="pj-mono">{{ x.toolNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag></div>
      </header>
      <div class="inv-item">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="it-now"><h2 id="it-now">Where it is</h2><p class="inv-lead">{{ where(x) }}</p>@if (x.condition && x.state !== 'IN') { <p class="inv-say">{{ x.condition }}</p> }
            @if (x.workerNo && x.state === 'OUT') { <button type="button" class="pj-link" (click)="navigate.emit('workers/' + x.workerNo)">Open {{ x.worker }}’s page</button> }</section>
          <section class="uch-card" aria-labelledby="it-loans"><h2 id="it-loans">Who had it</h2>
            <ul class="uch-lines">@for (l of x.loans; track l.loanNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('workers/' + l.workerNo)">{{ l.worker }}</button><small>{{ loan(l) }}</small></div>@if (l.state === 'LOST') { <pj-tag [tone]="l.recover && !l.recoveredOn ? 'problem' : 'neutral'">Lost</pj-tag> } @else if (l.damaged) { <pj-tag tone="pending">Came back broken</pj-tag> }</li>
            } @empty { <li class="uch-none">It has not been lent yet.</li> }</ul></section>
          @if (x.papers.length) { <section class="uch-card" aria-labelledby="it-pap"><h2 id="it-pap">Photos and papers</h2><app-uch-papers [papers]="x.papers" /></section> }
        </div>
        <div class="uch-side tpl-case-do">
          @if (acts(x)) { <section class="uch-card tpl-do inv-do" aria-labelledby="it-do"><h2 id="it-do">What next</h2>
            @if (x.may.recovered) { <p class="inv-say">{{ x.worker }} owes <b>{{ rupees(x.owed) }}</b> for it.</p><button type="button" class="pj-btn pj-btn-main" (click)="asking.set(recover(x))">Settle it</button> }
            @if (x.may.return) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(back(x))">Take it back</button> }
            @if (x.may.lend) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(lend(api, { tool: x }))">Lend it</button> }
            @if (x.may.repaired) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(repaired(x))">It is repaired</button> }
            @if (x.may.seen) { <button type="button" class="pj-btn pj-btn-secondary" (click)="seen()">I have seen it today</button> }
            @if (x.state === 'REPAIR' && may('disposal.propose')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('dispose?kind=TOOL&search=' + x.toolNo)">Propose to dispose of it</button> }
            @if (x.may.lost) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(lost(x))">Report it lost</button> }</section> }
          <section class="uch-card" aria-labelledby="it-a"><h2 id="it-a">About it</h2><pj-summary-list [rows]="facts()" />
            <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="sheets.labels([label(x)])">Print its label</button><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('items/' + x.item)">Open the item</button></div>
            @if (x.may.unnumber) { <button type="button" class="pj-link" (click)="asking.set(unnumber(x))">Take its number off</button> }</section>
          @if (x.history.length) { <section class="uch-card" aria-labelledby="it-h"><h2 id="it-h">What happened</h2><app-uch-history [rows]="x.history" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvToolComponent extends InvRecord<InvTool> {
  protected readonly list = 'tools';
  readonly tag = toolTag;
  readonly lend = lendAsk;
  readonly back = toolBackAsk;
  readonly lost = toolLostAsk;
  readonly recover = recoverAsk;
  readonly repaired = repairedAsk;
  readonly unnumber = unnumberAsk;
  readonly label = toolLabel;
  readonly acts = (x: InvTool) => Object.entries(x.may).some(([k, v]) => v && !['unnumber', 'receive', 'waive'].includes(k)) || (x.state === 'REPAIR' && this.may('disposal.propose'));
  readonly refused = signal('');
  readonly facts = computed(() => {
    const x = this.r()!;
    return this.rows(['Store', x.storeName], ['Shelf', x.bin], ['Price', this.num(x.price) && this.rupees(x.price)], ['Last seen', x.seenOn && `${this.date(x.seenOn)}${x.seenBy ? `, by ${x.seenBy}` : ''}`], ['Correction asked', x.correctionNo, true]);
  });

  where(x: InvTool): string {
    switch (x.state) {
      case 'OUT': return `${x.worker} has it since ${this.date(x.lentOn)}. It is to be back by ${this.date(x.dueOn)}.`;
      case 'IN': return `In ${x.storeName}${x.bin ? `, shelf ${x.bin}` : ''}. It can be lent.`;
      case 'REPAIR': return `In ${x.storeName}, waiting to be repaired.`;
      case 'LOST': return 'Reported lost. It is written off once this is approved.';
      case 'SELL': return `In ${x.storeName}, put up for disposal.`;
      default: return 'It is no longer with the city.';
    }
  }

  loan(l: InvToolLoan): string {
    const end = l.state === 'OUT' ? `Since ${this.date(l.lentOn)}, to be back by ${this.date(l.dueOn)}` : l.returnedOn ? `${this.date(l.lentOn)} to ${this.date(l.returnedOn)}` : `Lent on ${this.date(l.lentOn)}`;
    return [end, l.jobRef ? `for ${l.jobRef}` : '', l.note || '', l.recoveredText ? `${l.recoveredText.toLowerCase()}, ${l.recoveredRef}` : ''].filter(Boolean).join(', ');
  }

  seen(): void {
    this.refused.set('');
    this.api.post<{ message?: string }>(`${this.path}/seen`, {}).subscribe({ next: (r) => this.answered({ text: r?.message || 'Noted.' }), error: (e) => this.refused.set(refusalText(e)) });
  }
}
