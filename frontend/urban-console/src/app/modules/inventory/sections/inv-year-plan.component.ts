import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { InvOptions, InvPage, InvPlan, InvPlanRow } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjRegister, PjTone } from '../../../shared/ui';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { planAsk, planLineAsk } from '../inv-buying';
import { can, qty, roughly } from '../inv-utils';

const STATE: Record<InvPlan['state'], { tone: PjTone; text: string }> = { DRAFT: { tone: 'neutral', text: 'Being prepared' }, SENT: { tone: 'pending', text: 'With the Commissioner' }, APPROVED: { tone: 'done', text: 'Approved' } };

/** What each department will need in a year and what it will cost (SRS INV-FR-003): worked out from use, corrected, then approved. */
@Component({
  selector: 'app-inv-year-plan',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, UchHistoryComponent],
  template: `
    @if (said(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="said.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open the plan" (retry)="load()" /> }
    @else if (known(); as k) {
      @if (!k.items.length) {
        <pj-empty-state icon="ri-calendar-2-line" heading="No plan yet" [text]="manages() ? 'It is worked out from what each department used. You correct it, and the Commissioner approves it.' : 'The stores officer has not prepared one yet.'">@if (manages()) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(make())">Work out the plan</button> }</pj-empty-state>
      } @else if (plan(); as p) {
        <section class="uch-card inv-year" aria-labelledby="iy-h">
          <div class="inv-year-name"><h2 id="iy-h">Buying in {{ p.year }}</h2><pj-tag [tone]="STATE[p.state].tone">{{ STATE[p.state].text }}</pj-tag>
            @if (k.items.length > 1) { <select class="pj-input" aria-label="Year" (change)="open($any($event.target).value)">@for (y of k.items; track y.year) { <option [value]="y.year" [selected]="y.year === p.year">{{ y.year }}</option> }</select> }</div>
          <dl class="inv-sums"><div><dt>The plan comes to</dt><dd>{{ rupees(p.value) }}</dd></div><div><dt>Ordered so far</dt><dd>{{ rupees(p.ordered) }}</dd></div>@if (p.outside) { <div><dt>Ordered outside the plan</dt><dd class="uch-bad">{{ rupees(p.outside) }}</dd></div> }@if (p.budget?.budget) { <div><dt>Budget for stock</dt><dd [class.uch-bad]="p.value > p.budget!.budget">{{ rupees(p.budget!.budget) }}</dd></div> }</dl>
          @if (p.budget?.budget && p.value > p.budget!.budget) { <p class="uch-bad inv-year-note">The plan is {{ rupees(p.value - p.budget!.budget) }} more than the budget.</p> } @else if (!p.budget?.budget) { <p class="ptx-muted inv-year-note">Finance has no budget for stock in {{ p.year }} yet.</p> }
          @if (p.decideNote) { <p class="uch-why inv-year-note">{{ p.decidedBy }}: {{ p.decideNote }}</p> }
          <div class="pj-btn-row inv-year-note">
            @if (p.can.decide) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(decide(p))">Decide</button> }
            @if (p.can.change) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(send(p))">Send for approval</button><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(line(o(), p))">Add an item</button> }
            @if (manages() && (free().length || p.can.change)) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(make())">{{ free().length ? 'Work out another year' : 'Work it out again' }}</button> }
          </div>
        </section>
        <div class="inv-year-body">
          <section class="uch-card" aria-labelledby="iy-dep"><h2 id="iy-dep">By department</h2>
            <ul class="inv-deps">@for (g of p.groups; track $index) { <li><button type="button" [attr.aria-pressed]="r.filters().department === g.department" (click)="only(g.department)"><span><b>{{ g.departmentName }}</b><small>{{ g.head || 'No budget head named' }}</small></span><b>{{ rupees(g.value) }}</b><i [style.width.%]="100 * g.value / p.groups[0].value" aria-hidden="true"></i></button></li> }</ul></section>
          <section class="ptx-register" aria-label="What is planned">
            <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search the plan" placeholder="Name or code" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" [showFilters]="false" (remove)="r.setFilter('department', '')" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
            <div class="pj-table-wrap"><table class="pj-table" [attr.aria-busy]="r.loading()"><caption class="pj-sr-only">Planned for {{ p.year }}, {{ r.total() }} lines</caption>
              <thead><tr><th scope="col">Item</th><th scope="col" class="pj-num pj-col-md">Used in a year</th><th scope="col" class="pj-num">Planned</th><th scope="col" class="pj-num pj-col-md">About</th><th scope="col" class="pj-num pj-col-lg">Ordered so far</th>@if (p.can.change) { <th scope="col"><span class="pj-sr-only">Change</span></th> }</tr></thead>
              <tbody>@for (x of r.rows(); track x.department + x.code) { <tr><td><button type="button" class="pj-link inv-cell-name" (click)="navigate.emit('items/' + x.code)">{{ x.name }}</button><span class="ptx-cell-note">{{ x.departmentName }}@if (x.note) {. {{ x.note }}}</span></td><td class="pj-num pj-col-md">{{ x.used ? qty(x.used, x.unit) : '–' }}</td><td class="pj-num"><b>{{ qty(x.quantity, x.unit) }}</b></td><td class="pj-num pj-col-md">{{ rupees(x.value) }}</td><td class="pj-num pj-col-lg">{{ x.ordered ? qty(x.ordered, x.unit) : '–' }}</td>@if (p.can.change) { <td class="uch-cell-act"><button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Change ' + x.name + ', ' + x.departmentName" (click)="asking.set(line(o(), p, x))">Change</button></td> }</tr> }</tbody></table>
              @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-search-line" heading="Nothing matches" text="Try other words, or take off the department." /> }
              <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="line" many="lines" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /></div>
          </section>
        </div>
        <section class="uch-card" aria-labelledby="iy-hist"><h2 id="iy-hist">What happened</h2><p class="ptx-muted">Prepared by {{ p.madeBy }} on {{ date(p.madeAt) }}@if (p.growthPercent) {, with {{ p.growthPercent }}% added}</p><app-uch-history [rows]="p.history" /></section>
      } @else { <pj-skeleton shape="block" height="160px" /><pj-skeleton shape="block" height="380px" /> }
    } @else { <pj-skeleton shape="block" height="160px" /><pj-skeleton shape="block" height="380px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvYearPlanComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly STATE = STATE;
  readonly qty = qty;
  readonly rupees = roughly;
  readonly date = dateText;
  readonly line = planLineAsk;
  readonly known = signal<(InvPage<{ year: string; state: string; value: number }> & { years: string[] }) | null>(null);
  readonly plan = signal<InvPlan | null>(null);
  readonly failed = signal(false);
  readonly said = signal('');
  readonly asking = signal<Ask | null>(null);
  private year = '';
  readonly r = new PjRegister<InvPlanRow, { department: string }>((q) => this.api.get<InvPlan>(`/plans/${this.year}`, q).pipe(tap({ next: (p) => this.plan.set(p), error: () => this.failed.set(true) })), { department: '' }, { department: (v) => this.plan()?.groups.find((g) => g.department === v)?.departmentName || v });
  readonly manages = computed(() => can(this.o(), 'buy.manage'));
  /** Years that have no plan yet. */
  readonly free = computed(() => { const k = this.known(); return k ? k.years.filter((y) => !k.items.some((p) => p.year === y)) : []; });

  ngOnInit(): void {
    this.load();
  }

  load(year = this.year): void {
    this.failed.set(false);
    this.api.get<any>('/plans', { limit: 20 }).subscribe({
      next: (k) => { this.known.set(k); if (k.items.length) this.open(k.items.some((p: any) => p.year === year) ? year : k.items[0].year); },
      error: () => this.failed.set(true),
    });
  }

  open(year: string): void {
    if (year !== this.year) this.r.filters.set({ department: '' });
    this.year = year;
    this.r.reload();
  }

  only(department: string): void {
    this.r.setFilter('department', this.r.filters().department === department ? '' : department);
  }

  make(): Ask {
    return planAsk(this.free().length ? this.free() : [this.year]);
  }

  send(p: InvPlan): Ask {
    return { heading: `Send the plan for ${p.year}`, intro: `It comes to ${roughly(p.value)}. It cannot be changed while the Commissioner has it.`, path: `/plans/${p.year}/send`, saveText: 'Send it', fields: [] };
  }

  decide(p: InvPlan): Ask {
    return {
      heading: `The plan for ${p.year}`, intro: `${roughly(p.value)}, prepared by ${p.madeBy}.`, path: `/plans/${p.year}/decide`, saveText: 'Save the decision',
      fields: [{ key: 'approve', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: 'Approve it' }, { value: 'no', text: 'Send it back to be corrected' }] }, { key: 'note', label: 'Note', kind: 'long', optional: true, hint: 'Say what to correct, if it is sent back' }],
      rules: (v) => [[v['approve'] === 'no' && String(v['note'] || '').trim().length < 5, 'note', 'Say what to correct']], body: (v) => ({ approve: v['approve'] === 'yes', note: String(v['note'] || '').trim() || null }),
    };
  }

  answered(r: { text: string; answer?: any } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.said.set(r.text);
    this.load(r.answer?.year || this.year);
  }
}
