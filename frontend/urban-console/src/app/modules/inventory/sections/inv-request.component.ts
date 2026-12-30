import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvOptions, InvRequest, InvRequestLine } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { newKey } from '../../water/water-utils';
import { InvSheetsComponent } from '../parts/inv-sheets.component';
import { reasonAsk } from '../inv-registers';
import { awayText, can, num, qty, requestTag, rupees, sum, unitWord } from '../inv-utils';

/** What the store keeps aside of one line at one store. */
export const keptAt = (l: InvRequestLine, store: string): number => l.held.filter((h) => h.store === store).reduce((s, h) => sum(s, h.quantity), 0);

/**
 * One request from the day it was asked to the job it was used on (SRS INV-FR-004, 008): what was asked and for which job, where it lies,
 * nearest first, and on the right what this person can do next. This is the page that shows the whole of the stores at once.
 */
@Component({
  selector: 'app-inv-request',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, FormsModule, IconComponent, InvSheetsComponent, UchCityMapComponent, UchHistoryComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('requests')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All requests</button>
    <app-inv-sheets #sheets />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span>@if (slip(); as s) { <button type="button" class="pj-btn pj-btn-secondary" (click)="sheets.paper('slip', s)">Print the slip</button> }<button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set(''); slip.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this request" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.jobTitle || x.jobTypeText }}</h1><p>{{ x.departmentName }}@if (x.wardNumber) {, ward {{ x.wardNumber }}} <span class="pj-mono">{{ x.requestNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag().tone">{{ tag().text }}</pj-tag><span [class.uch-bad]="x.late">@if (x.urgent) { Urgent, needed }@else { Needed } {{ x.neededBy === today ? 'today' : 'by ' + date(x.neededBy) }}</span></div>
        <ol class="tpl-steps" [attr.aria-label]="stepLine()">@for (s of x.steps; track s.name) { <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stopped]="s.state === 'stopped'" [attr.aria-current]="s.state === 'now' ? 'step' : null"><span>{{ s.name }}</span>@if (s.at) { <small>{{ date(s.at) }}</small> }</li> }</ol>
      </header>
      <div class="tpl-case">
        <div class="uch-side tpl-case-about">
          <section class="uch-card" aria-labelledby="ir-what"><h2 id="ir-what">What was asked</h2>
            <ul class="uch-lines">@for (l of x.lines; track l.lineNo) {
              <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('items/' + l.item)">{{ l.name }}</button><small>{{ progress(l) }}</small>@if (l.hazardous) { <small class="inv-care"><app-icon name="ri-alert-line" [size]="14"></app-icon> {{ l.careNote }}</small> }</div><span>{{ qty(l.asked, l.unit) }}</span></li> }</ul>
            @if (cost(x); as c) { <p class="inv-total"><span>{{ c.text }}</span> <b>{{ rupees(c.value) }}</b></p> }</section>
          <section class="uch-card" aria-labelledby="ir-job"><h2 id="ir-job">The job</h2><pj-summary-list [rows]="job()" />
            @if (x.jobType === 'WATER_COMPLAINT' && x.jobRef) { <p class="ptx-muted">What is given is added to the complaint’s own list of material.</p> }</section>
        </div>
        <div class="tpl-case-map">
          <section class="uch-card" aria-labelledby="ir-where"><div class="uch-block-head"><h2 id="ir-where">Where it is</h2>@if (near()) { <p class="ptx-muted">Nearest first</p> }</div>
            @for (l of x.lines; track l.lineNo) {
              <div class="inv-where"><h3>{{ l.name }}</h3>
                @if (left(l) > 0 || l.held.length) {
                  <ul>@for (h of l.held; track h.store) { <li class="kept"><app-icon name="ri-bookmark-3-line" [size]="16"></app-icon><span>{{ h.name }}</span><b>{{ qty(h.quantity, l.unit) }} kept aside</b></li> }
                    @for (w of l.where; track w.store) { <li [class.short]="w.free < need(l)"><app-icon name="ri-store-3-line" [size]="16"></app-icon><span>{{ w.name }}@if (w.metres != null) { <small>{{ away(w.metres) }}</small> }</span><b>{{ qty(w.free, l.unit) }} free</b></li> }
                    @if (!l.where.length && !l.held.length) { <li class="none"><app-icon name="ri-shopping-cart-2-line" [size]="16"></app-icon><span>None left in any store. It has to be bought.</span></li> }
                    @if (l.toBuy > 0) { <li class="none"><app-icon name="ri-shopping-cart-2-line" [size]="16"></app-icon><span>{{ qty(l.toBuy, l.unit) }} waiting to be bought@if (l.purchaseNo) {, <span class="pj-mono">{{ l.purchaseNo }}</span>}</span></li> }</ul>
                } @else { <p class="ptx-muted">{{ l.given > 0 ? 'All of it has been given.' : 'Not approved.' }}</p> }
              </div>
            }</section>
          @if (marks().length > 1) { <app-uch-city-map [marks]="marks()" [label]="'Map of the job and the stores that have the material'" height="min(44vh, 360px)" (go)="navigate.emit($event)" /> }
          @if (x.slips.length) {
            <section class="uch-card" aria-labelledby="ir-slips"><h2 id="ir-slips">Given so far</h2>
              <ul class="uch-lines">@for (s of x.slips; track s.slipNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('slips?view=all&search=' + s.slipNo)">{{ s.givenTo }}</button><small>{{ date(s.givenOn) }}, by {{ s.givenBy }}, from {{ s.store }}</small></div><button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Print slip ' + s.slipNo" (click)="sheets.paper('slip', s.slipNo)">Print</button></li> }</ul></section>
          }
        </div>
        <div class="uch-side tpl-case-do">
          @if (x.may.decide) {
            <form class="uch-card tpl-do inv-do" aria-labelledby="ir-do" (submit)="$event.preventDefault(); decide(true)" novalidate><h2 id="ir-do">Your decision</h2>
              @for (l of x.lines; track l.lineNo) { <label class="inv-n"><span>{{ l.name }}</span><span class="inv-n-box"><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [max]="l.asked" [name]="'a' + l.lineNo" [(ngModel)]="n[l.lineNo]" /><em>{{ unitWord(l.unit, n[l.lineNo]) }}</em></span></label> }
              <pj-field label="Give from"><select class="pj-input" name="store" [(ngModel)]="store"><option value="">The nearest store that has it</option>@for (s of x.stores; track s.code) { <option [value]="s.code">{{ s.name }}@if (s.metres != null) {, {{ away(s.metres) }}}</option> }</select></pj-field>
              <pj-field label="Note" [optional]="true" [error]="noteError()"><textarea class="pj-input" rows="2" name="note" [(ngModel)]="note"></textarea></pj-field>
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
              <div class="tpl-act"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Approve</button></div>
              <div class="tpl-act"><button type="button" class="pj-btn pj-btn-danger" [disabled]="busy()" (click)="decide(false)">Refuse</button></div>
              <p class="ptx-muted inv-after">What is in stock is kept aside at once. What is not is sent to be bought.</p></form>
          } @else if (x.may.give && from().length) {
            <form class="uch-card tpl-do inv-do" aria-labelledby="ir-give" (submit)="$event.preventDefault(); give()" novalidate><h2 id="ir-give">Give it</h2>
              @if (from().length > 1) { <pj-field label="From"><select class="pj-input" name="giveFrom" [ngModel]="store" (ngModelChange)="pickStore($event)">@for (s of from(); track s.code) { <option [value]="s.code">{{ s.name }}</option> }</select></pj-field> } @else { <p class="ptx-muted inv-after">From {{ from()[0].name }}</p> }
              @for (l of ready(); track l.lineNo) { <label class="inv-n"><span>{{ l.name }} <small>of {{ qty(kept(l, store), l.unit) }}</small></span><span class="inv-n-box"><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [max]="kept(l, store)" [name]="'g' + l.lineNo" [(ngModel)]="n[l.lineNo]" /><em>{{ unitWord(l.unit, n[l.lineNo]) }}</em></span></label> }
              <pj-field label="Given to" [error]="tried() && givenTo.trim().length < 2 ? 'Enter the name of who takes it' : ''"><input class="pj-input" name="givenTo" autocomplete="off" [(ngModel)]="givenTo" /></pj-field>
              <pj-field label="Mobile" [optional]="true" [error]="tried() && mobile && !mobileOk() ? 'Enter ten digits' : ''"><input class="pj-input" name="mobile" inputmode="numeric" maxlength="10" autocomplete="off" [(ngModel)]="mobile" /></pj-field>
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
              <div class="tpl-act"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Give it</button></div>
              <p class="ptx-muted inv-after">What expires first is taken first. A slip is made to print.</p></form>
          } @else {
            <section class="uch-card" aria-labelledby="ir-now"><h2 id="ir-now">Where it stands</h2><p>{{ standing() }}</p>@if (x.decideNote) { <p class="uch-why">{{ x.decideNote }}</p> }</section>
          }
          @if (x.may.cancel) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(callOff())">Call off this request</button> }
          <section class="uch-card" aria-labelledby="ir-hist"><h2 id="ir-hist">What happened</h2><app-uch-history [rows]="x.history" /></section>
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvRequestComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly sheets = viewChild.required(InvSheetsComponent);
  readonly r = signal<InvRequest | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly slip = signal('');
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly tried = signal(false);
  readonly noteError = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly qty = qty;
  readonly unitWord = unitWord;
  readonly rupees = rupees;
  readonly date = dateText;
  readonly away = awayText;
  readonly kept = keptAt;
  readonly today = new Date().toLocaleDateString('en-CA');
  readonly tag = computed(() => requestTag(this.r()!));
  readonly near = computed(() => this.r()!.lines.some((l) => l.where.some((w) => w.metres != null)));
  /** The person's own stores that keep something aside for this request. */
  readonly from = computed(() => {
    const mine = new Set(this.o().stores.filter((s) => s.mine).map((s) => s.code)), out = new Map<string, string>();
    for (const l of this.r()?.lines || []) for (const h of l.held) if (mine.has(h.store)) out.set(h.store, h.name);
    return [...out].map(([code, name]) => ({ code, name }));
  });
  readonly stepLine = computed(() => { const s = this.r()!.steps, i = s.findIndex((x) => x.state === 'now'); return i < 0 ? 'Steps' : `Step ${i + 1} of ${s.length}: ${s[i].name}`; });
  readonly job = computed<PjSummaryRow[]>(() => {
    const x = this.r()!, out: PjSummaryRow[] = [], add = (label: string, value: any, mono = false) => value && out.push({ label, value: String(value), mono });
    add('Kind of work', x.jobTypeText); add('Job number', x.jobRef, true); add('Asked by', x.askedBy); add('Asked on', dateText(x.askedAt)); add('Note', x.note); add('Approved by', x.decidedBy);
    return out;
  });
  /** The job, with every store that has or keeps some of it. */
  readonly marks = computed<UchMark[]>(() => {
    const x = this.r()!;
    if (x.latitude == null || x.longitude == null) return [];
    const has = new Map<string, number>();
    for (const l of x.lines) for (const s of new Set([...l.held, ...l.where].map((w) => w.store))) has.set(s, (has.get(s) || 0) + 1);
    return [{ id: 'job', kind: 'event', icon: 'ri-map-pin-line', lat: x.latitude, lng: x.longitude, title: x.jobTitle || x.jobTypeText, text: 'Where the material is needed', go: `requests/${x.requestNo}`, full: x.urgent },
      ...this.o().stores.filter((s) => has.has(s.code) && s.latitude != null).map((s) => ({ id: s.code, kind: 'booking' as const, icon: 'ri-store-3-line', lat: s.latitude!, lng: s.longitude!, title: s.name, text: `Has ${has.get(s.code)} of the ${x.lines.length} items asked for`, go: `stores/${s.code}` }))];
  });
  n: Record<number, number | null> = {};
  store = '';
  note = '';
  givenTo = '';
  mobile = '';
  private key = newKey();

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvRequest>(`/requests/${encodeURIComponent(this.no())}`).subscribe({ next: (x) => this.show(x), error: () => this.failed.set(!this.r()) });
  }

  private show(x: InvRequest): void {
    this.r.set(x);
    this.tried.set(false);
    this.problem.set('');
    this.note = '';
    this.key = newKey();
    if (x.may.decide) { this.store = x.store || ''; this.n = Object.fromEntries(x.lines.map((l) => [l.lineNo, l.asked])); }
    else this.pickStore(this.from().find((s) => s.code === x.store)?.code || this.from()[0]?.code || '');
  }

  pickStore(code: string): void {
    this.store = code;
    this.n = Object.fromEntries(this.r()!.lines.map((l) => [l.lineNo, keptAt(l, code)]));
  }

  ready(): InvRequestLine[] {
    return this.r()!.lines.filter((l) => keptAt(l, this.store) > 0);
  }

  left(l: InvRequestLine): number {
    return sum(this.r()!.state === 'ASKED' ? l.asked : l.approved, -l.given);
  }

  need(l: InvRequestLine): number {
    return sum(this.left(l), -l.held.reduce((s, h) => s + h.quantity, 0));
  }

  progress(l: InvRequestLine): string {
    const s = this.r()!.state;
    if (s === 'ASKED') return l.estValue != null ? `About ${rupees(l.estValue)}` : '';
    if (s === 'REFUSED') return 'Refused';
    return [l.approved !== l.asked ? `${qty(l.approved, l.unit)} approved` : '', l.given ? `${qty(l.given, l.unit)} given` : '', l.toBuy ? `${qty(l.toBuy, l.unit)} to be bought` : ''].filter(Boolean).join(', ') || 'Approved';
  }

  cost(x: InvRequest): { text: string; value: number } | null {
    if (!can(this.o(), 'value.view')) return null;
    if (num(x.cost)) return { text: 'Cost to this job so far', value: num(x.cost)! };
    return x.estValue ? { text: 'About', value: x.estValue } : null;
  }

  standing(): string {
    const x = this.r()!;
    switch (x.state) {
      case 'ASKED': return x.mine && can(this.o(), 'request.approve') ? 'Someone else has to approve what you asked for yourself.' : `Waiting for ${x.needs === 'COMMISSIONER' ? 'the Commissioner' : 'an officer of the department'} to approve it.`;
      case 'WAITING': return 'Approved. None of it is in stock yet; it is kept aside for this job as soon as it arrives.';
      case 'PART': return 'Part of it is kept aside in the store and can be collected. The rest is waited for.';
      case 'READY': return `Kept aside at ${x.storeName || 'the store'} and can be collected.`;
      case 'GIVEN': return 'All of it has been given.';
      case 'REFUSED': return 'It was refused.';
      default: return 'It was called off.';
    }
  }

  mobileOk(): boolean {
    return /^[6-9]\d{9}$/.test(this.mobile.trim());
  }

  callOff(): Ask {
    return reasonAsk('Call off this request', `/requests/${encodeURIComponent(this.no())}/cancel`, 'Call it off', 'Anything kept aside goes back to the shelves.');
  }

  decide(yes: boolean): void {
    this.noteError.set(!yes && this.note.trim().length < 5 ? 'Say why it is refused' : '');
    this.problem.set('');
    if (this.busy() || this.noteError()) return;
    const x = this.r()!;
    if (yes) {
      const bad = x.lines.find((l) => this.n[l.lineNo] == null || this.n[l.lineNo]! < 0 || this.n[l.lineNo]! > l.asked);
      if (bad) { this.problem.set(`Enter ${qty(bad.asked, bad.unit)} or less of ${bad.name}`); return; }
      if (!x.lines.some((l) => this.n[l.lineNo]! > 0)) { this.problem.set('Nothing is approved. Refuse it instead'); return; }
    }
    this.send(`decide`, { approve: yes, note: this.note.trim() || null, store: this.store || null, lines: yes ? x.lines.map((l) => ({ lineNo: l.lineNo, quantity: this.n[l.lineNo] })) : [] });
  }

  give(): void {
    this.tried.set(true);
    this.problem.set('');
    if (this.busy() || this.givenTo.trim().length < 2 || (this.mobile && !this.mobileOk())) return;
    const lines = this.ready(), bad = lines.find((l) => (this.n[l.lineNo] || 0) > keptAt(l, this.store) || (this.n[l.lineNo] || 0) < 0);
    if (bad) { this.problem.set(`Only ${qty(keptAt(bad, this.store), bad.unit)} of ${bad.name} is kept aside`); return; }
    const out = lines.filter((l) => (this.n[l.lineNo] || 0) > 0).map((l) => ({ lineNo: l.lineNo, quantity: this.n[l.lineNo] }));
    if (!out.length) { this.problem.set('Enter how much is given'); return; }
    this.send('give', { store: this.store, givenTo: this.givenTo.trim(), mobile: this.mobile.trim() || null, lines: out, clientKey: this.key });
  }

  private send(step: 'decide' | 'give', body: any): void {
    this.busy.set(true);
    this.api.post<{ message: string; slipNo?: string }>(`/requests/${encodeURIComponent(this.no())}/${step}`, body).subscribe({
      next: (r) => { this.busy.set(false); this.done.set(r.message); this.slip.set(r.slipNo || ''); this.givenTo = ''; this.mobile = ''; this.load(); },
      error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); },
    });
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
