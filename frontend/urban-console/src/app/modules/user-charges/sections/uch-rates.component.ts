import { NgTemplateOutlet } from '@angular/common';
import { Component, OnInit, computed, inject, input, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, RegisterSpec, WorkRegisterComponent, fact, refusalText } from '../../../shared/register';
import { PJ_UI, PjFormError } from '../../../shared/ui';
import { GROUP_TEXT, can, monthFrom, monthOptions, num, rupees, stateTag } from '../uch-utils';

const BASES = [['FLAT', 'One amount for all'], ['SLAB', 'By size, in steps'], ['AREA', 'For every 100 sq ft'], ['BED', 'For every bed'], ['ROOM', 'For every room'], ['KG', 'For every kg of waste a day']];
const SIZES: Record<string, [string, string]> = { AREA: ['Built-up area', 'sq ft'], BED: ['Beds', 'beds'], ROOM: ['Rooms', 'rooms'], KG: ['Waste a day', 'kg'] };
const PER: Record<string, string> = { FLAT: '', AREA: ' for every 100 sq ft', BED: ' for every bed', ROOM: ' for every room', KG: ' for every kg a day' };

/** A rate in words: "₹60", "₹100 to 500 sq ft, ₹200 to 1000 sq ft, ₹400 above". */
export function rateText(r: any): string {
  if (!r) return 'No rate yet';
  const least = num(r.minimum) ? `, at least ${rupees(r.minimum)}` : '';
  if (r.basis !== 'SLAB') return `${rupees(r.amount)}${PER[r.basis] || ''}${least}`;
  const unit = SIZES[r.slabBy]?.[1] || '';
  return `${r.slabs.map((s: any) => `${rupees(s.amount)} ${s.upTo ? `up to ${Number(s.upTo)} ${unit}` : 'above'}`).join(', ')}${least}`;
}

/** Rates (UCH-FR-003, 004): what each kind of user pays today, what is coming, and a new rate with its effect before anyone approves it. */
@Component({
  selector: 'app-uch-rates',
  standalone: true,
  imports: [...PJ_UI, NgTemplateOutlet, AskDialogComponent, FormsModule, WorkRegisterComponent],
  template: `
    <ng-template #decisions>
      <section class="uch-block" aria-labelledby="ur-all"><h2 id="ur-all">Rates sent and approved</h2><pj-work-register [spec]="spec()" [api]="api" (saved)="load()" /></section>
    </ng-template>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (form(); as f) {
      <form class="uch-card uch-rate-form" (submit)="$event.preventDefault(); save()" novalidate aria-labelledby="ur-new">
        <h2 id="ur-new" tabindex="-1">Propose a rate for {{ f.name.toLowerCase() }}</h2>
        <p class="ptx-muted">Today: {{ f.today }}. The Commissioner approves a new rate before it counts.</p>
        <pj-error-summary [errors]="errors()" />
        <div class="uch-form">
          <pj-field label="How it is worked out"><select id="basis" class="pj-input" name="basis" [(ngModel)]="f.basis" (ngModelChange)="changed()">@for (b of bases; track b[0]) { <option [value]="b[0]">{{ b[1] }}</option> }</select></pj-field>
          @if (f.basis === 'SLAB') {
            <pj-field label="The steps count"><select class="pj-input" name="slabBy" [(ngModel)]="f.slabBy" (ngModelChange)="changed()">@for (s of sizeKeys; track s) { <option [value]="s">{{ sizes[s][0] }}</option> }</select></pj-field>
          } @else {
            <pj-field label="Amount a month (₹)" [error]="errorOf('amount')"><input id="amount" class="pj-input" name="amount" type="number" min="0" step="0.01" inputmode="decimal" [(ngModel)]="f.amount" (ngModelChange)="changed()" /></pj-field>
          }
          <pj-field label="The least anyone pays (₹)" [optional]="true"><input class="pj-input" name="minimum" type="number" min="0" step="0.01" inputmode="decimal" [(ngModel)]="f.minimum" (ngModelChange)="changed()" /></pj-field>
          <pj-field label="Counts from"><select class="pj-input" name="effectiveFrom" [(ngModel)]="f.effectiveFrom" (ngModelChange)="changed()">@for (m of months; track m.value) { <option [value]="m.value">1 {{ m.text }}</option> }</select></pj-field>
          <pj-field label="Council resolution number" [error]="errorOf('resolutionNo')"><input id="resolutionNo" class="pj-input" name="resolutionNo" maxlength="80" [(ngModel)]="f.resolutionNo" (ngModelChange)="changed()" /></pj-field>
        </div>
        @if (f.basis === 'SLAB') {
          <fieldset class="uch-slabs" id="slabs"><legend>Steps</legend>
            @if (errorOf('slabs'); as e) { <p class="uch-bad" role="alert">{{ e }}</p> }
            @for (s of f.slabs; track $index; let i = $index; let last = $last) {
              <div class="uch-slab">
                @if (last) { <span class="uch-slab-rest">{{ i ? 'Above that' : 'Any size' }}</span> }
                @else { <pj-field [label]="'Up to (' + sizes[f.slabBy][1] + ')'"><input class="pj-input" type="number" min="1" [name]="'upTo' + i" [(ngModel)]="s.upTo" (ngModelChange)="changed()" /></pj-field> }
                <pj-field label="Amount a month (₹)"><input class="pj-input" type="number" min="0" step="0.01" [name]="'slab' + i" [(ngModel)]="s.amount" (ngModelChange)="changed()" /></pj-field>
                @if (f.slabs.length > 1 && !last) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="f.slabs.splice(i, 1); changed()">Remove<span class="pj-sr-only"> step {{ i + 1 }}</span></button> }
              </div>
            }
            @if (f.slabs.length < 12) { <button type="button" class="pj-btn pj-btn-secondary" (click)="f.slabs.splice(f.slabs.length - 1, 0, { upTo: null, amount: null }); changed()">Add a step</button> }
          </fieldset>
        }
        @if (effect(); as e) {
          <dl class="uch-effect" aria-live="polite">
            <div><dt>Billed a month now</dt><dd>{{ rupees(e.monthBefore) }}</dd></div><div><dt>With this rate</dt><dd>{{ rupees(e.monthAfter) }}</dd></div><div><dt>Accounts that pay more</dt><dd>{{ e.payMore }}</dd></div><div><dt>That pay less</dt><dd>{{ e.payLess }}</dd></div>
            @if (e.sizeNotKnown) { <div><dt>Size not known yet</dt><dd>{{ e.sizeNotKnown }}</dd></div> }
          </dl>
        }
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="preview()" [disabled]="busy()">See what it changes</button><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Send to the Commissioner</button><button type="button" class="pj-btn pj-btn-tertiary" (click)="form.set(null)">Go back</button></div>
      </form>
    } @else {
      <!-- what waits for the Commissioner comes first for the Commissioner -->
      @if (approver()) { <ng-container [ngTemplateOutlet]="decisions" /> }
      <section class="uch-block" aria-labelledby="ur-now">
        <div class="uch-block-head"><h2 id="ur-now">What each kind of user pays</h2>@if (can(o(), 'rates.propose')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(kindAsk())">Add a kind of user</button> }</div>
        @if (failed()) { <pj-error-state heading="We could not load the rates" (retry)="load()" /> }
        @else if (groups().length) {
          <div class="uch-rate-groups">@for (g of groups(); track g.code) {
            <section class="uch-card" [attr.aria-label]="g.name"><h3>{{ g.name }}</h3><ul class="uch-lines">@for (c of g.rows; track c.code) {
              <li><div><b>{{ c.nameEn }}</b><small>{{ c.code === 'VENDOR' ? 'Set under Street vending fees, in Settings' : rateText(c.rate) }}@if (c.nextRate) {. From {{ date(c.nextRate.effectiveFrom) }}: {{ rateText(c.nextRate) }}}</small><small>{{ c.users }} {{ c.users === 1 ? 'account' : 'accounts' }}@if (!c.isActive) {, not in use}</small></div>
                @if (can(o(), 'rates.propose')) { <div class="uch-line-acts">@if (c.code !== 'VENDOR') { <button type="button" class="pj-btn pj-btn-secondary" (click)="start(c)">New rate<span class="pj-sr-only"> for {{ c.nameEn }}</span></button> }<button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(kindAsk(c))">Rename<span class="pj-sr-only"> {{ c.nameEn }}</span></button></div> }</li> }</ul></section>
          }</div>
        } @else { <pj-skeleton shape="block" height="240px" /> }
      </section>
      @if (!approver()) { <ng-container [ngTemplateOutlet]="decisions" /> }
    }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchRatesComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly api = inject(UchService);
  readonly bases = BASES;
  readonly sizes = SIZES;
  readonly sizeKeys = Object.keys(SIZES);
  readonly months = monthOptions(0, 14);
  readonly rows = signal<any[]>([]);
  readonly failed = signal(false);
  readonly form = signal<any>(null);
  readonly effect = signal<any>(null);
  readonly errors = signal<PjFormError[]>([]);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly rupees = rupees;
  readonly date = dateText;
  readonly can = can;
  readonly rateText = rateText;
  readonly approver = computed(() => can(this.o(), 'rates.approve'));
  readonly register = viewChild(WorkRegisterComponent);
  readonly groups = computed(() => [...new Set(this.rows().map((r) => r.grp))].map((code) => ({ code, name: GROUP_TEXT[code] || code, rows: this.rows().filter((r) => r.grp === code) })));

  readonly spec = computed<RegisterSpec>(() => ({
    path: '/rates', label: 'Rates', one: 'rate', many: 'rates', placeholder: 'Kind of user or resolution', icon: 'ri-scales-line', emptyHeading: 'No rates here', emptyText: 'Propose the first from the list above.', groupKey: 'status',
    groups: [{ value: 'PROPOSED', text: 'To approve' }, { value: 'APPROVED', text: 'Approved' }, { value: 'REFUSED', text: 'Refused' }, { value: '', text: 'All' }],
    id: (x) => x.id, title: (x) => x.categoryName, tag: (x) => stateTag(x.status, { PROPOSED: 'To approve', APPROVED: 'Approved', REFUSED: 'Refused' }[x.status as string] || x.status), detail: (x) => `/rates/${x.id}`,
    columns: [{ head: 'Kind of user', text: (x) => x.categoryName }, { head: 'Rate a month', text: (x) => rateText(x) }, { head: 'Counts from', text: (x) => dateText(x.effectiveFrom), from: 'md' }, { head: 'Resolution', text: (x) => x.resolutionNo, from: 'lg' }],
    facts: (x) => {
      const e = x.effect;
      return [...fact('Rate a month', rateText(x)), ...fact('Worked out', x.basisText), ...fact('Counts from', dateText(x.effectiveFrom)), ...fact('Council resolution', x.resolutionNo), ...fact('Proposed by', x.proposedBy ? `${x.proposedBy}, ${dateText(x.proposedAt)}` : ''), ...fact('Decided by', x.decidedBy ? `${x.decidedBy}, ${dateText(x.decidedAt)}` : ''), ...fact('Note', x.decisionNote),
        ...(e ? [...fact('Billed a month now', rupees(e.monthBefore)), ...fact('With this rate', rupees(e.monthAfter)), ...fact('Pay more', `${e.payMore} accounts`), ...fact('Pay less', `${e.payLess} accounts`)] : [])];
    },
    actions: (x) => (x.status === 'PROPOSED' && can(this.o(), 'rates.approve') ? [{ text: 'Decide', ask: () => ({
      heading: `Rate for ${x.categoryName.toLowerCase()}`, intro: `${rateText(x)}, from ${dateText(x.effectiveFrom)}. Resolution ${x.resolutionNo}.`, path: `/rates/${x.id}/decide`, saveText: 'Save the decision',
      fields: [{ key: 'approve', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: 'Approve it' }, { value: 'no', text: 'Refuse it' }] }, { key: 'note', label: 'Note', kind: 'long', optional: true, hint: 'Say why, if it is refused' }],
      rules: (v) => [[v['approve'] === 'no' && String(v['note'] || '').trim().length < 5, 'note', 'Say why it is refused']], body: (v) => ({ ...v, approve: v['approve'] === 'yes' }),
    }) }] : []),
  }));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<any[]>('/categories').subscribe({ next: (r) => this.rows.set(r), error: () => this.failed.set(true) });
  }

  start(c: any): void {
    const r = c.rate;
    this.changed();
    this.errors.set([]);
    this.form.set({
      code: c.code, name: c.nameEn, today: rateText(r), basis: r?.basis || 'FLAT', amount: num(r?.amount) || null, slabBy: r?.slabBy || 'AREA', minimum: num(r?.minimum) || null, resolutionNo: '', effectiveFrom: monthFrom(1),
      slabs: r?.slabs?.length ? r.slabs.map((s: any) => ({ upTo: num(s.upTo), amount: num(s.amount) })) : [{ upTo: null, amount: null }, { upTo: null, amount: null }],
    });
    setTimeout(() => document.getElementById('ur-new')?.focus());
  }

  changed(): void {
    this.effect.set(null);
    this.problem.set('');
  }

  errorOf(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  /** What is sent; null, with the reasons shown, when something is missing. */
  private body(forSaving: boolean): any {
    const f = this.form(), slab = f.basis === 'SLAB', errors: PjFormError[] = [];
    if (!slab && !(Number(f.amount) > 0)) errors.push({ fieldId: 'amount', text: 'Enter an amount above zero' });
    if (slab) {
      const ups = f.slabs.slice(0, -1).map((s: any) => Number(s.upTo));
      if (f.slabs.some((s: any) => s.amount === null || s.amount === '') || ups.some((n: number) => !(n > 0))) errors.push({ fieldId: 'slabs', text: 'Fill in every step' });
      else if (ups.some((n: number, i: number) => i > 0 && n <= ups[i - 1])) errors.push({ fieldId: 'slabs', text: 'Each step must go higher than the one before' });
    }
    if (forSaving && String(f.resolutionNo).trim().length < 3) errors.push({ fieldId: 'resolutionNo', text: 'Enter the Council resolution number' });
    this.errors.set(errors);
    if (errors.length) return null;
    return {
      categoryCode: f.code, basis: f.basis, amount: slab ? 0 : f.amount, slabBy: slab ? f.slabBy : null, slabs: slab ? f.slabs.map((s: any, i: number) => ({ upTo: i === f.slabs.length - 1 ? null : s.upTo, amount: s.amount })) : [],
      minimum: f.minimum || 0, resolutionNo: String(f.resolutionNo).trim() || 'not given yet', effectiveFrom: f.effectiveFrom,
    };
  }

  preview(): void {
    const b = this.body(false);
    if (b) this.send('/rates/preview', b, (e) => this.effect.set(e));
  }

  save(): void {
    const b = this.body(true);
    if (b) this.send('/rates', b, (r) => { this.form.set(null); this.done.set(r.message || 'Sent to the Commissioner.'); this.load(); });
  }

  private send(path: string, body: any, then: (r: any) => void): void {
    this.busy.set(true);
    this.problem.set('');
    this.api.post(path, body).subscribe({ next: (r) => { this.busy.set(false); then(r); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }

  kindAsk(c?: any): Ask {
    return {
      heading: c ? `Change ${c.nameEn}` : 'Add a kind of user', method: 'put', saveText: 'Save', path: (v) => `/categories/${encodeURIComponent(c?.code || String(v['code']).trim().toUpperCase())}`,
      fields: [
        ...(c ? [] : [{ key: 'code', label: 'Short code', kind: 'text' as const, min: 2, hint: 'Capital letters, such as CINEMA' }]), { key: 'nameEn', label: 'Name', kind: 'text', min: 2, value: c?.nameEn || '' }, { key: 'nameTe', label: 'Name in Telugu', kind: 'text', min: 2, value: c?.nameTe || '' },
        { key: 'grp', label: 'Group', kind: 'select', value: c?.grp || '', options: Object.entries(GROUP_TEXT).filter(([g]) => g !== 'VENDOR').map(([value, text]) => ({ value, text })) }, { key: 'isActive', label: 'In use', kind: 'tick', optional: true, value: c ? c.isActive : true },
      ],
      body: (v) => ({ ...v, code: c?.code || String(v['code']).toUpperCase() }),
    };
  }

  answered(d: { text: string } | null): void {
    this.asking.set(null);
    if (!d) return;
    this.done.set(d.text);
    this.load();
  }
}
