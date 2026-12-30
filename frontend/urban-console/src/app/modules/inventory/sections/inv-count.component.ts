import { Component, computed, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { map } from 'rxjs/operators';
import { InvCount, InvCountLine, InvItem, InvStore } from '../../../core/models/inv.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { ConfirmDialogComponent, PJ_UI } from '../../../shared/ui';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { countTag } from '../inv-care';
import { InvPickComponent } from '../parts/inv-pick.component';
import { InvScanComponent } from '../parts/inv-scan.component';
import { reasonAsk } from '../inv-registers';
import { dayFrom, unitWord } from '../inv-utils';
import { InvStep } from './inv-purchase.component';
import { InvRecord } from './inv-record';

export interface CountShelf { bin: string | null; name: string; lines: InvCountLine[] }

/** The lines shelf by shelf, in the order a person walks past them. */
export function shelvesOf(lines: InvCountLine[]): CountShelf[] {
  const out = new Map<string, CountShelf>();
  for (const l of lines) {
    const key = l.bin || '';
    if (!out.has(key)) out.set(key, { bin: l.bin, name: l.bin ? `Shelf ${l.bin}${l.binName ? `, ${l.binName}` : ''}` : 'No shelf', lines: [] });
    out.get(key)!.lines.push(l);
  }
  return [...out.values()].sort((a, b) => (a.bin === null ? 1 : b.bin === null ? -1 : a.bin.localeCompare(b.bin, undefined, { numeric: true })));
}

/** One count (SRS INV-FR-013): counted without seeing the books, handed in, then each difference is explained and decided by someone else. */
@Component({
  selector: 'app-inv-count',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, ConfirmDialogComponent, FormsModule, IconComponent, InvPickComponent, InvScanComponent, UchHistoryComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('counts')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All counts</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this count" (retry)="load()" /> }
    @else if (r(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.kindText }}, {{ x.storeName }}</h1><p>{{ x.what }} <span class="pj-mono">{{ x.countNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag>@if (x.state === 'OPEN') { <span [class.uch-bad]="x.late">Finished by {{ date(x.dueOn) }}</span> }</div>
        @if (x.state !== 'OPEN' && x.value != null) { <div class="inv-item-now"><b>{{ signed(x.value) }}</b><span>{{ x.value < 0 ? 'less than the books say' : x.value > 0 ? 'more than the books say' : 'the books agree' }}</span></div> }
        <ol class="tpl-steps" aria-label="Where it stands">@for (s of steps(x); track s.name) { <li [class.done]="s.state === 'done'" [class.now]="s.state === 'now'" [class.stopped]="s.state === 'stopped'" [attr.aria-current]="s.state === 'now' ? 'step' : null"><span>{{ s.name }}</span>@if (s.at) { <small>{{ date(s.at) }}</small> }</li> }</ol>
      </header>
      <div class="inv-item">
        <div class="uch-side">
          @if (x.may.count) {
            <section class="uch-card inv-count-find"><app-inv-scan holder="Item or shelf" action="Find" (found)="jump($event)" />@if (lost()) { <p class="uch-bad" role="alert">{{ lost() }}</p> }</section>
          }
          @if (x.state === 'COUNTED' || x.state === 'SETTLING' || x.state === 'DONE') {
            <form class="uch-card" aria-labelledby="ic-off" (submit)="$event.preventDefault(); settle()" novalidate><h2 id="ic-off">{{ off().length ? 'What differs' : 'Everything agrees' }}</h2>
              @if (!off().length) { <p class="inv-say">All {{ count(x.lines) }} lines are as the books say.</p> }
              @if (x.may.settle) { <p class="inv-say">Say why each differs. Someone else then decides, and only then do the stock and the books change.</p> }
              @else if (off().length && x.state === 'COUNTED') { <p class="inv-say">The stores officer looks into each difference next.</p> }
              <ul class="inv-off">@for (l of off(); track l.id) {
                <li><div class="inv-off-top"><div><b>{{ l.name }}</b><small>{{ place(l) }}</small></div>
                    <dl><div><dt>Books</dt><dd>{{ qty(l.recorded, l.unit) }}</dd></div><div><dt>Counted</dt><dd>{{ qty(l.counted, l.unit) }}</dd></div><div class="diff"><dt>{{ l.difference! > 0 ? 'More' : 'Less' }}</dt><dd>{{ qty(abs(l.difference!), l.unit) }}</dd></div>@if (num(l.value)) { <div><dt>Worth</dt><dd>{{ signed(l.value!) }}</dd></div> }</dl></div>
                  @if (l.note) { <small>Said while counting: {{ l.note }}</small> }
                  @if (x.may.settle && !l.correctionNo) {
                    <label class="inv-why"><span>Why it differs</span><input class="pj-input" maxlength="300" [name]="'w' + l.id" [(ngModel)]="why[l.id]" [disabled]="!!again()[l.id]" [attr.aria-invalid]="tried() && !again()[l.id] && short(l)" /></label>
                    @if (tried() && !again()[l.id] && short(l)) { <p class="uch-bad" role="alert">Say why, in a few words</p> }
                    <label class="inv-tick"><input type="checkbox" [name]="'g' + l.id" [checked]="!!again()[l.id]" (change)="tick(l.id)" /><span>Have it counted again</span></label>
                  } @else if (l.reason) { <p class="inv-said">{{ l.reason }}@if (l.correctionNo) { &ngsp;<button type="button" class="pj-link pj-mono" (click)="navigate.emit('corrections?state=&search=' + l.correctionNo)">{{ l.correctionNo }}</button> }</p><div><pj-tag [tone]="l.correctionState === 'APPROVED' ? 'done' : l.correctionState === 'REFUSED' ? 'problem' : 'pending'">{{ l.correctionState === 'APPROVED' ? 'Approved' : l.correctionState === 'REFUSED' ? 'Refused' : 'Waits for a decision' }}</pj-tag></div> }
                </li> }</ul>
              @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
              @if (x.may.settle) { <div class="pj-btn-row">@if (ticked().length) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="recount()">Send {{ lineWord(ticked().length) }} back to be counted</button> } @else { <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Send for a decision</button> }</div> }
            </form>
          }
          @if (x.state === 'OPEN') {
            @for (s of shelves(); track s.bin) {
              <section class="uch-card inv-sheet" [attr.id]="'shelf-' + (s.bin || '')" tabindex="-1" [attr.aria-label]="s.name"><div class="uch-block-head"><h2>{{ s.name }}</h2><span class="ptx-muted">{{ did(s) }} of {{ s.lines.length }}</span></div>
                <ul>@for (l of s.lines; track l.id) {
                  <li [class.done]="l.counted != null" [attr.id]="'line-' + l.id"><div><b>{{ l.name }}</b>@if (l.nameTe) { <small lang="te">{{ l.nameTe }}</small> }<small>{{ about(l) }}</small>@if (l.again) { <small class="inv-says">Please count this again</small> }</div>
                    @if (x.may.count) {
                      <label class="inv-n-box"><span class="pj-sr-only">How much {{ l.name }} lies here, in {{ l.unit }}</span><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [attr.data-line]="l.id" [value]="l.counted ?? ''" (change)="keep(l, $any($event.target).value)" (keydown.enter)="$event.preventDefault(); next($any($event.target))" [attr.aria-invalid]="!!errs()[l.id]" /><em>{{ unitWord(l.unit, l.counted) }}</em></label>
                      <app-icon class="inv-kept" [name]="saving()[l.id] ? 'ri-loader-4-line' : l.counted != null ? 'ri-checkbox-circle-fill' : 'ri-checkbox-blank-circle-line'" [size]="22" [attr.aria-label]="saving()[l.id] ? 'Saving' : l.counted != null ? 'Counted' : 'Not counted yet'"></app-icon>
                      @if (errs()[l.id]; as e) { <p class="uch-bad" role="alert">{{ e }}</p> }
                    } @else { <span>{{ l.counted != null ? 'Counted' : 'Not yet' }}</span> }</li> }</ul></section>
            }
          }
        </div>
        <div class="uch-side tpl-case-do inv-act">
          @if (x.state === 'OPEN') {
            <section class="uch-card" [class.tpl-do]="x.may.count" aria-labelledby="ic-do"><h2 id="ic-do">{{ x.may.count ? 'Your count' : 'How far it is' }}</h2>
              <p class="inv-lead">{{ made() }} of {{ lineWord(x.items.length) }} counted</p><div class="inv-got" aria-hidden="true"><i [style.width.%]="(100 * made()) / (x.items.length || 1)"></i></div>
              @if (x.may.count) { <p class="inv-say">Enter what you see. Enter 0 where nothing lies. What the books say is shown once you hand it in.</p>
                @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
                <button type="button" class="pj-btn pj-btn-main" [disabled]="made() < x.items.length || busy() || !!inFlight()" (click)="sure.set(true)">Hand it in</button> }
            </section>
            @if (x.may.count) { <section class="uch-card" aria-labelledby="ic-x"><h2 id="ic-x">Something not on the list?</h2><app-inv-pick label="Find what you saw" (picked)="asking.set(foundAsk(x, $event))" /></section> }
          }
          <section class="uch-card" aria-labelledby="ic-a"><h2 id="ic-a">About it</h2><pj-summary-list [rows]="facts()" />@if (x.may.stop) { <button type="button" class="pj-link" (click)="asking.set(stopAsk())">Stop this count</button> }</section>
          @if (x.history.length) { <section class="uch-card" aria-labelledby="ic-h"><h2 id="ic-h">What happened</h2><app-uch-history [rows]="x.history" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="130px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
    <pj-confirm-dialog [open]="sure()" heading="Hand in the count?" confirmLabel="Hand it in" [destructive]="false" (confirm)="handIn()" (cancel)="sure.set(false)">You cannot change the numbers after this. The differences are then shown to the stores officer.</pj-confirm-dialog>
  `,
})
export class InvCountComponent extends InvRecord<InvCount> {
  protected readonly list = 'counts';
  private readonly scan = viewChild(InvScanComponent);
  readonly tag = countTag;
  readonly abs = Math.abs;
  readonly unitWord = unitWord;
  readonly lineWord = (n: number) => plural(n, 'line');
  readonly signed = (v: number) => (v < 0 ? `−${this.rupees(-v)}` : v > 0 ? `+${this.rupees(v)}` : this.rupees(0));
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly sure = signal(false);
  readonly problem = signal('');
  readonly lost = signal('');
  readonly saving = signal<Record<string, boolean>>({});
  readonly errs = signal<Record<string, string>>({});
  readonly again = signal<Record<string, boolean>>({});
  why: Record<string, string> = {};
  readonly shelves = computed(() => shelvesOf(this.r()?.items || []));
  readonly made = computed(() => (this.r()?.items || []).filter((l) => l.counted != null).length);
  readonly off = computed(() => (this.r()?.items || []).filter((l) => !!l.difference));
  readonly ticked = computed(() => this.off().filter((l) => this.again()[l.id]).map((l) => l.id));
  readonly inFlight = computed(() => Object.values(this.saving()).filter(Boolean).length);
  readonly facts = computed(() => {
    const x = this.r()!;
    return this.rows(['Store', x.storeName], ['Counted by', x.countedBy || x.counter || 'Whoever keeps the store'], ['Handed in', x.countedAt && this.date(x.countedAt)], ['Started by', `${x.plannedBy}, ${this.date(x.plannedAt)}`], ['Settled on', x.state === 'DONE' && x.doneAt && this.date(x.doneAt)], ['Why it was stopped', x.stopReason]);
  });

  protected override opened(x: InvCount): void {
    this.tried.set(false);
    this.problem.set('');
    this.again.set({});
    for (const l of x.items) this.why[l.id] ??= l.reason || '';
  }

  steps(x: InvCount): InvStep[] {
    if (x.state === 'STOPPED') return [{ name: 'Started', state: 'done', at: x.plannedAt }, { name: 'Stopped', state: 'stopped' }];
    const at = ['OPEN', 'COUNTED', 'SETTLING', 'DONE'].indexOf(x.state), mark = (n: number) => (at > n || at === 3 ? 'done' : at === n ? 'now' : 'next') as InvStep['state'];
    return [{ name: 'Started', state: 'done', at: x.plannedAt }, { name: 'Counted', state: mark(0), at: x.countedAt }, { name: 'Explained', state: mark(1) }, { name: 'Decided', state: mark(2), at: x.doneAt }];
  }

  place(l: InvCountLine): string {
    return [l.bin ? `Shelf ${l.bin}` : 'No shelf', l.lotNo ? `lot ${l.lotNo}` : '', l.apart ? 'set apart' : '', l.foundExtra ? 'was not on the list' : ''].filter(Boolean).join(', ');
  }

  about(l: InvCountLine): string {
    return [l.item, l.lotNo ? `lot ${l.lotNo}` : '', l.expiresOn ? `last day ${this.date(l.expiresOn)}` : '', l.apart ? 'the part that is set apart' : ''].filter(Boolean).join(', ');
  }

  did(s: CountShelf): number {
    return s.lines.filter((l) => l.counted != null).length;
  }

  // ---- counting --------------------------------------------------------------------------------------------------------

  /** Each number is kept as it is entered, so a count can be left and gone on with. */
  keep(l: InvCountLine, text: string): void {
    const n = Number(text), set = (m: typeof this.errs, v: string) => m.update((e) => ({ ...e, [l.id]: v }));
    if (text.trim() === '' || !Number.isFinite(n) || n < 0) { set(this.errs, 'Enter 0 or more'); return; }
    set(this.errs, '');
    this.saving.update((s) => ({ ...s, [l.id]: true }));
    const end = () => this.saving.update((s) => ({ ...s, [l.id]: false }));
    this.api.post(`${this.path}/count`, { lineId: l.id, counted: n, note: null }).subscribe({
      next: () => { end(); this.r.update((x) => (x ? { ...x, items: x.items.map((i) => (i.id === l.id ? { ...i, counted: n, again: false } : i)) } : x)); },
      error: (e) => { end(); set(this.errs, refusalText(e)); },
    });
  }

  next(box: HTMLInputElement): void {
    const all = [...document.querySelectorAll<HTMLInputElement>('.inv-sheet input[data-line]')], after = all[all.indexOf(box) + 1];
    if (after) after.focus();
    else box.blur();
  }

  /** A scanned label brings its line, or its shelf, into view. */
  jump(link: string): void {
    this.lost.set('');
    const [page, query] = link.split('?'), item = page.startsWith('items/') ? page.slice(6) : '', bin = new URLSearchParams(query || '').get('bin'), here = this.r()!.items;
    const line = item && (here.find((l) => l.item === item && l.counted == null) || here.find((l) => l.item === item));
    if (line) this.show(`line-${line.id}`, `[data-line="${line.id}"]`);
    else if (bin && here.some((l) => l.bin === bin)) this.show(`shelf-${bin}`);
    else if (page.startsWith('tools/')) this.api.post<{ message?: string }>(`/${page}/seen`, {}).subscribe({ next: (r) => this.done.set(r?.message || 'The tool is marked as seen today.'), error: (e) => this.lost.set(refusalText(e)) });
    else this.lost.set(item ? 'This item is not on the list. If it lies here, add it as something you saw.' : 'This label is not part of the count.');
  }

  private show(id: string, box?: string): void {
    const el = document.getElementById(id);
    el?.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    ((box ? el?.querySelector(box) : el) as HTMLElement | null)?.focus({ preventScroll: true });
  }

  foundAsk(x: InvCount, i: InvItem): Ask {
    return {
      heading: `Add ${i.name}`, intro: 'It lies in this store and is not on the list.', path: `${this.path}/found`, saveText: 'Add it to the count',
      fields: [
        { key: 'counted', label: `How much lies there (${i.unit})`, kind: 'number', min: 0.001 },
        { key: 'bin', label: 'Shelf', kind: 'select', optional: true, load: () => this.api.get<InvStore>(`/stores/${encodeURIComponent(x.store)}`).pipe(map((s) => (s.bins || []).filter((b) => b.isActive).map((b) => ({ value: b.code, text: `${b.code}${b.name ? `, ${b.name}` : ''}` })))) },
        { key: 'lotNo', label: 'Lot number', kind: 'text', optional: true }, ...(i.shelfDays ? [{ key: 'expiresOn', label: 'Last day, as printed on it', kind: 'date' as const }] : []), { key: 'note', label: 'Note', kind: 'text', optional: true },
      ],
      body: (v) => ({ ...v, item: i.code }),
    };
  }

  handIn(): void {
    this.sure.set(false);
    this.send('hand-in', {});
  }

  stopAsk(): Ask {
    return reasonAsk('Stop this count', `${this.path}/stop`, 'Stop it', 'Nothing in stock changes.');
  }

  // ---- settling --------------------------------------------------------------------------------------------------------

  short(l: InvCountLine): boolean {
    return (this.why[l.id] || '').trim().length < 5;
  }

  tick(id: string): void {
    this.again.update((a) => ({ ...a, [id]: !a[id] }));
  }

  recount(): void {
    this.send('again', { lineIds: this.ticked() });
  }

  settle(): void {
    const open = this.off().filter((l) => !l.correctionNo);
    this.tried.set(true);
    if (!this.r()!.may.settle || this.ticked().length || open.some((l) => this.short(l))) return;
    this.send('settle', { lines: open.map((l) => ({ lineId: l.id, reason: this.why[l.id].trim() })) });
  }

  private send(step: string, body: unknown): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.problem.set('');
    this.api.post<{ message: string }>(`${this.path}/${step}`, body).subscribe({ next: (r) => { this.busy.set(false); this.scan()?.stop(); this.answered({ text: r.message }); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }
}
