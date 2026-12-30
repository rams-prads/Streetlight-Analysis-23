import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { InvHome, InvOptions, InvQueue } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PJ_UI, PjTask } from '../../../shared/ui';
import { greeting } from '../../user-charges/sections/uch-home.component';
import { InvLevelComponent } from '../parts/inv-level.component';
import { InvScanComponent } from '../parts/inv-scan.component';
import { STANDING, can, lastsText, num, qty, rupees, sum } from '../inv-utils';

/** The key each list keeps its buttons under, when it is not `state`. */
const GROUP_KEY: Record<string, string> = { requests: 'view', slips: 'view', moves: 'view', purchases: 'view', orders: 'view', receipts: 'view', expiry: 'view', fuel: 'view', workers: 'view', tools: 'view', counts: 'view', disposals: 'view', items: 'standing' };

/** Where a line of work leads. */
export function queueLink(q: Pick<InvQueue, 'page' | 'view'>): string {
  const page = q.page === 'transfers' ? 'moves' : q.page;
  if (page === 'plan') return `plan/${q.view}`;
  return q.view ? `${page}?${GROUP_KEY[page] || 'state'}=${encodeURIComponent(q.view)}` : page;
}

/** Home of the stores (SRS INV-FR-017): what is running out first, what waits for this person, and what is late. */
@Component({
  selector: 'app-inv-home',
  standalone: true,
  imports: [...PJ_UI, InvLevelComponent, InvScanComponent, PageHeaderComponent],
  template: `
    <pj-page-header [title]="hello" [hint]="today" tenancy="Level 2 — City / ULB municipal body">
      @for (a of shortcuts(); track a.go; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="navigate.emit(a.go)">{{ a.text }}</button> }
    </pj-page-header>
    @if (may('stock.give')) { <section class="uch-card"><app-inv-scan [big]="true" (found)="navigate.emit($event)" /></section> }
    @if (failed()) { <pj-error-state heading="We could not load your home page" (retry)="load()" /> }
    @else if (d(); as h) {
      <div class="pj-figures uch-figures">
        <pj-figure label="None left" [value]="'' + h.counts['out']" [context]="'of ' + plural(h.counts['all'], 'item')" />
        <pj-figure label="To order" [value]="'' + (h.counts['low'] + h.counts['reorder'])" context="At or below the point to order" />
        <pj-figure label="Near the last day" [value]="'' + h.expiring" [context]="h.setApart ? plural(h.setApart, 'lot') + ' set apart' : 'Within 60 days'" />
        @if (h.value != null) { <pj-figure label="Stock is worth" [value]="short(h.value)" [exact]="rupees(h.value)" [context]="plural(h.inStock, 'item') + ' in stock'" /> }
      </div>
      <div class="uch-home tpl-home">
        <section class="uch-card" aria-labelledby="ih-short"><div class="uch-block-head"><h2 id="ih-short">Running out first</h2>@if (h.counts['short'] > h.short.length) { <button type="button" class="pj-link" (click)="navigate.emit('items?standing=OUT')">All that are out</button> }</div>
          @if (h.short.length) { <p class="ptx-muted inv-key"><i class="least"></i> the least to keep <i></i> time to order</p> }
          <ul class="inv-levels">@for (x of h.short; track x.code) {
            <li><button type="button" class="pj-row-link" (click)="navigate.emit('items/' + x.code)">{{ x.name }}</button><span class="inv-levels-n" [class.uch-bad]="STANDING[x.standing].tone === 'problem'">{{ x.free > 0 ? qty(x.free, x.unit) : 'None left' }}</span>
              <app-inv-level [x]="x" [plain]="true" /><small>{{ under(x) }}</small></li>
          } @empty { <li class="none"><pj-empty-state icon="ri-checkbox-circle-line" heading="Nothing is running out" text="Items appear here when they fall to the point to order." /></li> }</ul></section>
        <section class="uch-card" aria-labelledby="ih-wait"><h2 id="ih-wait">Needs your attention</h2>
          @if (work().length) { <pj-task-list [tasks]="work()" (open)="navigate.emit(link(h.queues[+$event.id]))" /> } @else { <pj-empty-state icon="ri-checkbox-circle-line" heading="Nothing is waiting for you" text="New work appears here as it comes in." /> }</section>
      </div>
    } @else {
      <div class="pj-figures uch-figures" aria-hidden="true">@for (i of [1, 2, 3, 4]; track i) { <pj-skeleton shape="block" height="112px" /> }</div>
      <div class="uch-home tpl-home" aria-busy="true"><pj-skeleton shape="block" height="480px" /><pj-skeleton shape="block" height="480px" /></div>
    }
  `,
})
export class InvHomeComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  readonly d = signal<InvHome | null>(null);
  readonly failed = signal(false);
  readonly STANDING = STANDING;
  readonly rupees = rupees;
  readonly plural = plural;
  readonly qty = qty;
  readonly link = queueLink;
  readonly short = (v: number) => moneyShort(num(v));
  readonly hello = greeting(new Date().getHours());
  readonly today = new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  readonly shortcuts = computed(() => [
    { text: 'Give and return', go: 'slips', may: 'stock.give' }, { text: 'Ask for material', go: 'ask', may: 'request.ask' }, { text: 'Items', go: 'items', may: 'items.view' },
  ].filter((a) => can(this.o(), a.may)).slice(0, 2));
  readonly work = computed<PjTask[]>(() => (this.d()?.queues || []).map((q, i) => ({ q, i })).sort((a, b) => b.q.late - a.q.late)
    .map(({ q, i }) => ({ id: String(i), label: q.text, ...(q.late ? { tag: `${q.count}, ${q.late} late`, tone: 'problem' as const } : { count: q.count }) })));

  ngOnInit(): void {
    this.load();
  }

  may(k: string): boolean {
    return can(this.o(), k);
  }

  under(x: InvHome['short'][number]): string {
    const apart = sum(x.held, -x.free, -x.kept);
    return [lastsText(x), x.kept > 0 ? `${qty(x.kept, x.unit)} kept aside for requests` : '', x.free <= 0 && apart > 0 ? `${qty(apart, x.unit)} set apart or on the way` : '', x.onOrder > 0 ? `${qty(x.onOrder, x.unit)} on order` : 'nothing on order', x.need === 'V' ? 'vital' : ''].filter(Boolean).join(', ').replace(/^n/, 'N');
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvHome>('/home').subscribe({ next: (h) => this.d.set(h), error: () => this.failed.set(true) });
  }
}
