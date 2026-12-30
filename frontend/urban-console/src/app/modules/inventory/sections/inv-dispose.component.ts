import { Component, OnDestroy, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { Subject, catchError, debounceTime, of, startWith, switchMap } from 'rxjs';
import { InvDisposalChoice, InvDisposalSetup, InvOptions, InvPage, InvWay } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { waysFor } from '../inv-care';
import { InvPaper, InvPapersComponent } from '../parts/inv-papers.component';
import { count, qty, rupees, unitWord } from '../inv-utils';

type Kind = 'STOCK' | 'TOOL' | 'ASSET';
interface Line { x: InvDisposalChoice; kind: Kind; quantity: number | null; reserve: number | null }
export const choiceKey = (x: InvDisposalChoice): string => x.stockId || x.toolNo || x.assetId || '';
/** The value in the books, for a proposal that is still being made. */
export const bookOf = (l: { x: Pick<InvDisposalChoice, 'each'>; quantity: number | null }): number => Math.round((Number(l.quantity) || 0) * Number(l.x.each) * 100) / 100;

/** Proposing what the city no longer needs (SRS INV-FR-015). A board then decides, and nothing leaves the books before it has left the store. */
@Component({
  selector: 'app-inv-dispose',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent, InvPapersComponent, PageHeaderComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('disposals')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All disposals</button>
    <pj-page-header title="Propose a disposal" hint="Choose what the city no longer needs. A board decides, and it stays in the books until it has left the store." />
    @if (failed()) { <pj-error-state heading="We could not open the form" [todo]="failed()" (retry)="load()" /> } @else if (!setup()) { <pj-skeleton shape="block" height="320px" /> } @else {
    <form class="inv-ask" (submit)="$event.preventDefault(); send()" novalidate>
      <section class="uch-card" aria-labelledby="ds-what"><h2 id="ds-what">Choose what goes</h2>
        <div class="tpl-tabs inv-tabs" role="group" aria-label="What kind">@for (k of kinds(); track k.value) { <button type="button" [attr.aria-pressed]="kind() === k.value" (click)="turn(k.value)">{{ k.text }}</button> }</div>
        <pj-field label="Find it"><input class="pj-input" type="search" name="find" autocomplete="off" [placeholder]="kind() === 'STOCK' ? 'Name, code or lot' : 'Name or number'" [ngModel]="words()" (ngModelChange)="words.set($event); ask.next()" /></pj-field>
        <ul class="inv-choices" [attr.aria-busy]="looking()">@for (x of rows(); track key(x)) {
          <li><div><b>{{ x.name }}</b><small>{{ about(x) }}</small></div>@if (x.apart) { <pj-tag tone="pending">{{ kind() === 'TOOL' ? 'Broken' : 'Set apart' }}</pj-tag> }<button type="button" class="pj-btn pj-btn-secondary" [disabled]="has(x) || x.free <= 0" [attr.aria-label]="'Add ' + x.name" (click)="add(x)">{{ has(x) ? 'Added' : 'Add' }}</button></li>
        } @empty { @if (!looking()) { <li class="uch-none">Nothing matches.</li> } }</ul>
        @if (total() > rows().length) { <p class="ptx-muted">Showing {{ rows().length }} of {{ count(total()) }}. Search to find the others.</p> }
      </section>
      <section class="uch-card" aria-labelledby="ds-list"><h2 id="ds-list">The proposal</h2>
        <ul class="inv-basket inv-goes">@for (l of lines(); track key(l.x); let i = $index) {
          <li><div class="inv-basket-name"><b>{{ l.x.name }}</b><small>{{ l.x.place }}, {{ rupees(book(l)) }} in the books</small>@if (l.x.noAuction) { <small class="inv-care"><app-icon name="ri-alert-line" [size]="14"></app-icon> Only to an authorised recycler, or destroyed</small> }</div>
            @if (l.kind === 'STOCK') { <label class="inv-basket-n"><span class="pj-sr-only">How much {{ l.x.name }}</span><input class="pj-input" type="number" inputmode="decimal" min="0.001" step="any" [max]="l.x.free" [name]="'q' + i" [ngModel]="l.quantity" (ngModelChange)="put(i, { quantity: $event })" [attr.aria-invalid]="tried() && wrong(l)" /><span>{{ unitWord(l.x.unit || '', l.quantity) }}</span></label> }
            @if (f.way !== 'DESTROY') { <label class="inv-basket-n"><span>At least ₹</span><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [attr.aria-label]="'Least price for ' + l.x.name" [name]="'r' + i" [ngModel]="l.reserve" (ngModelChange)="put(i, { reserve: $event })" [attr.aria-invalid]="tried() && !(l.reserve! >= 0)" /></label> }
            <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Take off ' + l.x.name" (click)="off(i)">Remove</button>
            @if (tried() && wrong(l)) { <p class="uch-bad inv-spec" role="alert">Enter {{ qty(l.x.free, l.x.unit) }} or less</p> }</li>
        } @empty { <li class="uch-none">Nothing chosen yet.</li> }</ul>
        @if (tried() && !lines().length) { <p class="uch-bad" role="alert">Add at least one thing</p> }
        @if (lines().length) { <p class="inv-total"><span>In the books</span> <b>{{ rupees(worth()) }}</b></p> }
        <pj-field label="Title" [error]="err('title')"><input class="pj-input" name="title" maxlength="200" placeholder="Such as: worn-out pumps of 2018" [(ngModel)]="f.title" /></pj-field>
        <pj-field label="Why it goes" [error]="err('why')"><select class="pj-input" name="why" [(ngModel)]="f.why"><option value="">Choose</option>@for (w of setup()!.why; track w.value) { <option [value]="w.value">{{ w.text }}</option> }</select></pj-field>
        <pj-field label="What the board should know" [error]="err('reason')"><textarea class="pj-input" rows="3" name="reason" maxlength="1000" [(ngModel)]="f.reason"></textarea></pj-field>
        <fieldset class="pj-choices"><legend>How it goes</legend>@for (w of ways(); track w.value) { <label class="pj-choice"><input type="radio" name="way" [value]="w.value" [(ngModel)]="f.way" /><span>{{ w.text }}<small>{{ w.help }}</small></span></label> }</fieldset>
        @if (err('way'); as t) { <p class="uch-bad" role="alert">{{ t }}</p> }
        <app-inv-papers label="Photos or a report" [(papers)]="papers" (waiting)="sending.set($event)" />
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || sending()" [attr.aria-busy]="busy()">Put it before the board</button><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('disposals')">Cancel</button></div>
      </section>
    </form> }
  `,
})
export class InvDisposeComponent implements OnInit, OnDestroy {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  private route = inject(ActivatedRoute, { optional: true });
  readonly setup = signal<InvDisposalSetup | null>(null);
  readonly failed = signal('');
  readonly kind = signal<Kind>('STOCK');
  readonly words = signal('');
  readonly rows = signal<InvDisposalChoice[]>([]);
  readonly total = signal(0);
  readonly looking = signal(true);
  readonly lines = signal<Line[]>([]);
  readonly papers = signal<InvPaper[]>([]);
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly sending = signal(false);
  readonly problem = signal('');
  readonly key = choiceKey;
  readonly book = bookOf;
  readonly count = count;
  readonly qty = qty;
  readonly rupees = rupees;
  readonly unitWord = unitWord;
  readonly kinds = computed(() => [{ value: 'STOCK' as Kind, text: 'Stock' }, { value: 'TOOL' as Kind, text: 'Numbered tools' }, ...(this.setup()?.assets ? [{ value: 'ASSET' as Kind, text: 'Asset register' }] : [])]);
  readonly ways = computed(() => waysFor(this.lines().map((l) => l.x)));
  readonly worth = computed(() => this.lines().reduce((s, l) => s + bookOf(l), 0));
  readonly ask = new Subject<void>();
  f: { title: string; why: string; reason: string; way: InvWay | '' } = { title: '', why: '', reason: '', way: '' };
  private sub = this.ask.pipe(debounceTime(200), startWith(undefined), switchMap(() => {
    this.looking.set(true);
    return this.api.get<InvPage<InvDisposalChoice>>('/disposals/choices', { kind: this.kind(), search: this.words().trim(), limit: 20 }).pipe(catchError((e) => { this.problem.set(refusalText(e)); return of(null); }));
  }));
  private reading?: { unsubscribe(): void };

  ngOnInit(): void {
    const q = this.route?.snapshot.queryParamMap, kind = q?.get('kind');
    if (kind === 'TOOL' || kind === 'ASSET') this.kind.set(kind);
    this.words.set(q?.get('search') || '');
    this.load();
    this.reading = this.sub.subscribe((p) => { this.looking.set(false); if (p) { this.rows.set(p.items); this.total.set(p.total); } });
  }

  ngOnDestroy(): void {
    this.reading?.unsubscribe();
  }

  load(): void {
    this.failed.set('');
    this.api.get<InvDisposalSetup>('/disposals/setup').subscribe({ next: (s) => this.setup.set(s), error: (e) => this.failed.set(refusalText(e)) });
  }

  turn(k: Kind): void {
    this.kind.set(k);
    this.words.set('');
    this.ask.next();
  }

  about(x: InvDisposalChoice): string {
    if (x.free <= 0) return `${x.place}. All of it waits for a decision already`;
    return [x.toolNo || (x.assetId ? x.code : ''), x.stockId ? qty(x.free, x.unit) : '', x.place, x.lotNo ? `lot ${x.lotNo}` : '', x.expiresOn ? `last day ${dateText(x.expiresOn)}` : ''].filter(Boolean).join(', ');
  }

  has(x: InvDisposalChoice): boolean {
    return this.lines().some((l) => choiceKey(l.x) === choiceKey(x));
  }

  add(x: InvDisposalChoice): void {
    this.lines.update((all) => [...all, { x, kind: this.kind(), quantity: x.stockId ? x.free : 1, reserve: 0 }]);
    if (!this.ways().some((w) => w.value === this.f.way)) this.f.way = '';
  }

  put(i: number, v: Partial<Line>): void {
    this.lines.update((all) => all.map((l, k) => (k === i ? { ...l, ...v } : l)));
  }

  off(i: number): void {
    this.lines.update((all) => all.filter((_, k) => k !== i));
  }

  wrong(l: Line): boolean {
    return !(l.quantity! > 0) || l.quantity! > l.x.free;
  }

  err(k: 'title' | 'why' | 'reason' | 'way'): string {
    if (!this.tried()) return '';
    if (k === 'title') return this.f.title.trim().length >= 5 ? '' : 'Say in a few words what goes';
    if (k === 'why') return this.f.why ? '' : 'Choose why';
    if (k === 'way') return this.f.way ? '' : 'Choose how it goes';
    return this.f.reason.trim().length >= 10 ? '' : 'Say more, so the board can decide';
  }

  send(): void {
    this.tried.set(true);
    this.problem.set('');
    const sells = this.f.way !== 'DESTROY';
    if (this.busy() || this.sending() || !this.lines().length || this.lines().some((l) => this.wrong(l) || (sells && !(l.reserve! >= 0))) || (['title', 'why', 'reason', 'way'] as const).some((k) => this.err(k))) return;
    this.busy.set(true);
    this.api.post<{ disposalNo: string }>('/disposals', {
      title: this.f.title.trim(), why: this.f.why, reason: this.f.reason.trim(), way: this.f.way, papers: this.papers().map((p) => p.ref),
      lines: this.lines().map((l) => ({ stockId: l.x.stockId ?? null, quantity: l.x.stockId ? l.quantity : null, toolNo: l.x.toolNo ?? null, assetId: l.x.assetId ?? null, reserve: String(sells ? l.reserve : 0) })),
    }).subscribe({ next: (r) => { this.busy.set(false); this.navigate.emit(`disposals/${r.disposalNo}`); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }
}
