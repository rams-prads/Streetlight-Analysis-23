import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { InvLevelRow, InvLevels, InvOptions, InvPage } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { plural } from '../../../shared/format/pj-format';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { aboutQty, NEED_TEXT, can, count, qty, roughly } from '../inv-utils';

type LevelPage = InvPage<InvLevelRow> & { counts: { change: number; all: number }; grid: Record<string, number>; rules: { useLooksBack: number; safety: number; safetyVital: number; orderCovers: number } };
const RANK_TEXT: Record<string, string> = { A: 'Most of the money', B: 'Some of it', C: 'Little of it' };

/** Least, reorder and most for every item, worked out from its real use and delivery time (SRS INV-FR-003), with its rank by money and by need. */
@Component({
  selector: 'app-inv-levels',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    @if (said(); as t) { <div class="ptx-alert ptx-notice" [class.ok]="t.ok" [class.error]="!t.ok" [attr.role]="t.ok ? 'status' : 'alert'"><span>{{ t.text }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="said.set(null)">Dismiss</button></div> }
    <section class="uch-card inv-rank" aria-labelledby="il-rank">
      <div><h2 id="il-rank">What to watch</h2><p class="ptx-muted">Items by how much of the year’s money they take, and by how badly they are needed. Choose a box to see its items.</p>@if (rules(); as u) { <p class="ptx-muted">Levels come from the last {{ u.useLooksBack }} days of use and the days a delivery takes, with {{ u.safety }} days kept in hand, {{ u.safetyVital }} for vital items.</p> }</div>
      <table class="inv-grid"><caption class="pj-sr-only">Number of items by money and by need</caption><thead><tr><td></td>@for (v of needs; track v) { <th scope="col">{{ NEED[v] }}</th> }</tr></thead>
        <tbody>@for (a of ranks; track a) { <tr><th scope="row">{{ RANK[a] }}</th>@for (v of needs; track v) { <td><button type="button" [class.hot]="a !== 'C' && v === 'V'" [attr.aria-pressed]="on(a, v)" [disabled]="!grid()[a + v]" [attr.aria-label]="(grid()[a + v] || 0) + ' items: ' + RANK[a] + ', ' + NEED[v]" (click)="box(a, v)">{{ grid()[a + v] || 0 }}</button></td> }</tr> }</tbody></table>
    </section>
    <section class="ptx-register" aria-label="Levels">
      <div class="tpl-tabs" role="group" aria-label="Which items"><button type="button" [attr.aria-pressed]="r.filters().view === 'change'" (click)="r.setFilter('view', 'change')">To be changed @if (counts(); as c) { <span>{{ c.change }}</span> }</button><button type="button" [attr.aria-pressed]="r.filters().view === 'all'" (click)="r.setFilter('view', 'all')">All @if (counts(); as c) { <span>{{ c.all }}</span> }</button></div>
      <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search items" placeholder="Name or code" [(query)]="r.search" (search)="r.reload()" [filters]="chips()" [showFilters]="false" (remove)="r.setFilter($any($event), '')" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
      @if (r.failed()) { <pj-error-state heading="We could not work out the levels" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()"><caption class="pj-sr-only">Levels, {{ r.total() }} items</caption>
            <thead><tr>@if (sets()) { <th scope="col" class="inv-th-tick"><label class="inv-tick"><input type="checkbox" [checked]="allOn()" [disabled]="!changes().length" (change)="all($any($event.target).checked)" aria-label="Choose every change on this page" /></label></th> }<th scope="col">Item</th><th scope="col" class="pj-num pj-col-md">Used a month</th><th scope="col" class="pj-num pj-col-lg">Delivery takes</th><th scope="col" class="pj-num pj-col-md">Spent in a year</th><th scope="col">Least, order at, most</th></tr></thead>
            @if (r.loading() && !r.rows().length) { <tbody pjSkeletonRows [rows]="6" [columns]="sets() ? 6 : 5"></tbody> } @else {
              <tbody>@for (x of r.rows(); track x.code) { <tr [class.selected]="picked().has(x.code)">
                @if (sets()) { <td class="inv-th-tick">@if (x.change) { <label class="inv-tick"><input type="checkbox" [checked]="picked().has(x.code)" (change)="pick(x)" [attr.aria-label]="'Change the levels of ' + x.name" /></label> }</td> }
                <td><button type="button" class="pj-link inv-cell-name" (click)="navigate.emit('items/' + x.code)">{{ x.name }}</button><span class="ptx-cell-note">{{ NEED[x.need] }}, {{ RANK[x.rank].toLowerCase() }}</span></td>
                <td class="pj-num pj-col-md">{{ aboutQty(x.aMonth, x.unit) }}</td><td class="pj-num pj-col-lg">{{ plural(x.leadDays, 'day') }}<span class="ptx-cell-note">{{ x.leadIsReal ? 'as deliveries came' : 'as entered' }}</span></td><td class="pj-num pj-col-md">{{ rupees(x.spent) }}</td>
                <td class="inv-lv">@if (x.change) { <b>{{ three(x.new) }}</b><span class="ptx-cell-note">now {{ three(x.now) }}</span> } @else { {{ three(x.now) }}<span class="ptx-cell-note">as they should be</span> }</td></tr> }</tbody> }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-check-double-line" [heading]="r.narrowed() && r.search() ? 'Nothing matches' : 'No level has to change'" text="Levels are worked out again each time this page opens." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="item" many="items" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
      @if (picked().size) { <div class="inv-bar" role="status"><span>Set the levels of <b>{{ plural(picked().size, 'item') }}</b> as worked out</span><div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="set()">Set the levels</button><button type="button" class="pj-btn pj-btn-secondary" (click)="clear()">Clear</button></div></div> }
    </section>
  `,
})
export class InvLevelsComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  readonly needs = ['V', 'E', 'D'] as const;
  readonly ranks = ['A', 'B', 'C'] as const;
  readonly NEED = NEED_TEXT;
  readonly RANK = RANK_TEXT;
  readonly qty = qty;
  readonly rupees = roughly;
  readonly aboutQty = aboutQty;
  readonly plural = plural;
  readonly counts = signal<LevelPage['counts'] | null>(null);
  readonly grid = signal<Record<string, number>>({});
  readonly rules = signal<LevelPage['rules'] | null>(null);
  readonly picked = signal(new Map<string, InvLevelRow>());
  readonly busy = signal(false);
  readonly said = signal<{ ok: boolean; text: string } | null>(null);
  readonly r = new PjRegister<InvLevelRow, { view: string; rank: string; need: string }>((q) => this.api.get<LevelPage>('/levels', q).pipe(tap((p) => { this.counts.set(p.counts); this.grid.set(p.grid); this.rules.set(p.rules); })), { view: 'change', rank: '', need: '' }, { rank: (v) => RANK_TEXT[v], need: (v) => NEED_TEXT[v] });
  readonly chips = computed(() => this.r.chips().filter((c) => c.id !== 'view'));
  readonly sets = computed(() => can(this.o(), 'items.manage'));
  readonly changes = computed(() => this.r.rows().filter((x) => x.change));
  readonly allOn = computed(() => this.changes().length > 0 && this.changes().every((x) => this.picked().has(x.code)));

  ngOnInit(): void {
    this.r.load();
  }

  three(v: InvLevels): string {
    return `${count(v.min)}, ${count(v.reorder)}, ${count(v.max)}`;
  }

  on(a: string, v: string): boolean {
    return this.r.filters().rank === a && this.r.filters().need === v;
  }

  /** A box shows all its items; the same box again shows everything. */
  box(a: string, v: string): void {
    this.r.filters.set(this.on(a, v) ? { ...this.r.filters(), rank: '', need: '' } : { view: 'all', rank: a, need: v });
    this.r.reload();
  }

  pick(x: InvLevelRow): void {
    this.picked.update((m) => { const n = new Map(m); if (!n.delete(x.code)) n.set(x.code, x); return n; });
  }

  all(on: boolean): void {
    this.picked.update((m) => { const n = new Map(m); this.changes().forEach((x) => (on ? n.set(x.code, x) : n.delete(x.code))); return n; });
  }

  clear(): void {
    this.picked.set(new Map());
  }

  set(): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.api.post<{ message: string }>('/levels', { levels: [...this.picked().values()].map((x) => ({ item: x.code, minQty: x.new.min, reorderQty: x.new.reorder, maxQty: x.new.max })) }).subscribe({
      next: (a) => { this.busy.set(false); this.clear(); this.said.set({ ok: true, text: a.message }); this.r.load(); },
      error: (e) => { this.busy.set(false); this.said.set({ ok: false, text: refusalText(e) }); },
    });
  }
}
