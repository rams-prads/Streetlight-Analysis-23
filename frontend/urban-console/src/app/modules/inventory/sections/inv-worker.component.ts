import { Component, computed, signal } from '@angular/core';
import { InvWorker, InvWorkerGear, InvWorkerLoan } from '../../../core/models/inv.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { gearAsk, lendAsk, toolBackAsk, workerAsk, workerTag } from '../inv-care';
import { InvRecord } from './inv-record';

/** One worker (SRS INV-FR-012, 016): the gear they are due, all that was given, and the tools they hold. */
@Component({
  selector: 'app-inv-worker',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, UchHistoryComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('workers')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All workers</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this worker" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>{{ x.kindText ? x.kindText + ', ' : '' }}{{ x.departmentName }} <span class="pj-mono">{{ x.workerNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag>@if (!x.due.length && x.nextOn && !x.leftOn) { <span>Next on {{ date(x.nextOn) }}</span> }</div>
      </header>
      <div class="inv-item">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="iw-gear"><h2 id="iw-gear">What they are due</h2>
            <ul class="inv-gear">@for (g of x.gear; track g.item) {
              <li><div><b>{{ g.name }}</b><small>{{ qty(g.quantity, g.unit) }} every {{ months(g.months) }}</small></div><div><span>{{ g.lastOn ? 'Given ' + date(g.lastOn) : 'Not given yet' }}</span>@if (g.nextOn && g.due <= 0) { <small>Next on {{ date(g.nextOn) }}</small> }</div><pj-tag [tone]="due(g).tone">{{ due(g).text }}</pj-tag></li>
            } @empty { <li class="uch-none">{{ x.kind ? 'No gear is set for this kind of work. The Commissioner sets it in Settings.' : 'Their work needs no safety gear.' }}</li> }</ul></section>
          @if (x.loans.length) { <section class="uch-card" aria-labelledby="iw-tools"><h2 id="iw-tools">Tools</h2>
            <ul class="uch-lines">@for (l of x.loans; track l.loanNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('tools/' + l.toolNo)">{{ l.name }}</button><small>{{ loan(l) }}</small></div>
              <div class="inv-loan">@if (l.state === 'OUT') { @if (l.late) { <pj-tag tone="problem">Late</pj-tag> } @if (x.may.tools) { <button type="button" class="pj-btn pj-btn-secondary" [attr.aria-label]="'Take back ' + l.name" (click)="asking.set(back(x, l))">Take back</button> } } @else if (l.state === 'LOST') { <pj-tag [tone]="l.recover && !l.recoveredOn ? 'problem' : 'neutral'">{{ l.recover && !l.recoveredOn ? rupees(l.recover) + ' to recover' : 'Lost' }}</pj-tag> } @else if (l.damaged) { <pj-tag tone="pending">Came back broken</pj-tag> }</div></li> }</ul></section> }
          @if (x.given.length) { <section class="uch-card" aria-labelledby="iw-given"><h2 id="iw-given">What was given</h2>
            <ul class="uch-lines">@for (g of given(); track $index) { <li><div><b>{{ g.name }}</b><small>{{ date(g.givenOn) }}, {{ g.store }}, by {{ g.givenBy }}@if (g.earlyBecause) {. Early: {{ g.earlyBecause }}}</small></div><span>{{ qty(g.quantity, g.unit) }}</span></li> }</ul>
            @if (x.given.length > 6) { <button type="button" class="pj-link" [attr.aria-expanded]="all()" (click)="all.set(!all())">{{ all() ? 'Show the last 6' : 'Show all ' + x.given.length }}</button> }</section> }
        </div>
        <div class="uch-side tpl-case-do">
          @if (x.may.gear || x.may.tools) { <section class="uch-card tpl-do inv-do" aria-labelledby="iw-do"><h2 id="iw-do">Give or lend</h2>
            <p class="inv-say">{{ x.due.length ? dueText(x) : 'No gear is due now.' }}</p>
            @if (x.may.gear && x.gear.length) { <button type="button" class="pj-btn" [class.pj-btn-main]="x.due.length" [class.pj-btn-secondary]="!x.due.length" (click)="asking.set(give(o(), x))">{{ x.due.length ? 'Give what is due' : 'Give gear early' }}</button> }
            @if (x.may.tools) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(lend(api, { worker: x }))">Lend a tool</button> }</section> }
          <section class="uch-card" aria-labelledby="iw-a"><h2 id="iw-a">About them</h2><pj-summary-list [rows]="facts()" />@if (x.may.change) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(change(o(), api, x))">Change</button> }</section>
          @if (x.history.length) { <section class="uch-card" aria-labelledby="iw-h"><h2 id="iw-h">What happened</h2><app-uch-history [rows]="x.history" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvWorkerComponent extends InvRecord<InvWorker> {
  protected readonly list = 'workers';
  readonly all = signal(false);
  readonly tag = workerTag;
  readonly give = gearAsk;
  readonly lend = lendAsk;
  readonly change = workerAsk;
  readonly months = (n: number) => (n % 12 === 0 ? (n === 12 ? 'year' : `${n / 12} years`) : n === 1 ? 'month' : `${n} months`);
  readonly given = computed(() => this.r()!.given.slice(0, this.all() ? undefined : 6));
  readonly facts = computed(() => {
    const x = this.r()!;
    return this.rows(['Ward', x.ward], ['Mobile', x.mobile], ['Sizes', x.sizes], ['First day', this.date(x.joinedOn)], ['Last day', x.leftOn && this.date(x.leftOn)], ['Tools with them', x.tools ? plural(x.tools, 'tool') : 'None']);
  });

  due(g: InvWorkerGear): { tone: PjTone; text: string } {
    return g.due <= 0 ? { tone: 'done', text: 'Has it' } : g.free < g.due ? { tone: 'problem', text: 'Due, too few in stock' } : { tone: 'pending', text: `${this.qty(g.due, g.unit)} due` };
  }

  dueText(x: InvWorker): string {
    return `Due now: ${x.due.map((d) => `${d.name.toLowerCase()}, ${this.qty(d.quantity, d.unit)}`).join('; ')}.`;
  }

  loan(l: InvWorkerLoan): string {
    return l.state === 'OUT' ? `Since ${this.date(l.lentOn)}, to be back by ${this.date(l.dueOn)}` : l.state === 'LOST' ? `Reported lost, lent on ${this.date(l.lentOn)}` : `${this.date(l.lentOn)} to ${this.date(l.returnedOn)}`;
  }

  back(x: InvWorker, l: InvWorkerLoan) {
    return toolBackAsk({ toolNo: l.toolNo, name: l.name, worker: x.name });
  }
}
