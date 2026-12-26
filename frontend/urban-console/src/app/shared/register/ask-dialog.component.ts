import { AfterViewInit, Component, ElementRef, HostListener, OnDestroy, OnInit, computed, effect, input, output, signal, viewChild } from '@angular/core';
import { compressPhoto, currentPosition, dataUrlToBlob } from '../device/device';
import { IconComponent } from '../components/icon/icon.component';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../ui';
import { ShapeKind, ShapeMapComponent } from '../ui/shape-map.component';
import { readShapes } from './map-file';
import { Ask, AskField, AskOption, AskPreview, AskValues, RegisterApi, askBody, askProblems, askShown, askStart, shapeKindOf } from './ask';

/** Plain words for what the server refused. */
export function refusalText(err: any): string {
  if (err?.status === 0) return 'The server cannot be reached. Check the connection and try again.';
  const detail = err?.error?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((d: any) => String(d.msg).replace(/^Value error, /, '')).join('; ');
  if (err?.status === 403) return 'Your role does not allow this.';
  return err?.message || 'Something went wrong. Please try again.';
}

/**
 * One step as a form: the title, the questions in {@link Ask}, and Save and Go back. It checks the answers, sends them once, and
 * keeps itself open with the reason when the server refuses.
 */
@Component({
  selector: 'pj-ask',
  standalone: true,
  imports: [ErrorSummaryComponent, FieldComponent, IconComponent, ShapeMapComponent],
  template: `
    @let a = ask();
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" [attr.aria-labelledby]="id">
      <div class="ptx-modal-head"><h2 #title [id]="id" tabindex="-1" class="ask-title">{{ a.heading }}</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); save()" novalidate>
          <pj-error-summary [errors]="errors()" />
          @if (a.intro) { <p class="ask-intro">{{ a.intro }}</p> }
          <div class="ask-grid">
            @for (f of shown(); track f.key) {
              <div [class.wide]="wide(f)">
                @switch (f.kind) {
                  @case ('long') { <pj-field [label]="f.label" [hint]="f.hint || ''" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="!!f.optional" [error]="err(f.key)"><textarea class="pj-input" rows="3" maxlength="1000" [id]="f.key" [value]="v()[f.key]" (input)="set(f.key, $any($event.target).value)"></textarea></pj-field> }
                  @case ('select') { <pj-field [label]="f.label" [hint]="hintOf(f)" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="!!f.optional" [error]="err(f.key)"><select class="pj-input" [id]="f.key" (change)="set(f.key, $any($event.target).value)"><option value="">{{ f.optional ? f.none || L('None', 'ఏదీ లేదు') : L('Choose', 'ఎంచుకోండి') }}</option>@for (o of optionsOf(f); track o.value) { <option [value]="o.value" [selected]="o.value === v()[f.key]">{{ o.text }}</option> }</select></pj-field> }
                  @case ('choice') {
                    <fieldset class="pj-choices" [id]="f.key" tabindex="-1"><legend>{{ f.label }}</legend>
                      @if (f.hint) { <span class="pj-field-hint">{{ f.hint }}</span> }
                      @for (o of optionsOf(f); track o.value) { <label class="pj-choice"><input type="radio" [name]="id + f.key" [checked]="v()[f.key] === o.value" (change)="set(f.key, o.value)" /><span>{{ o.text }}@if (o.help) { <small class="pj-choice-help">{{ o.help }}</small> }</span></label> }
                      @if (err(f.key)) { <p class="ask-error" role="alert">{{ err(f.key) }}</p> }
                    </fieldset>
                  }
                  @case ('many') {
                    <pj-field [label]="f.label" [hint]="hintOf(f)" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="!!f.optional" [error]="err(f.key)">
                      <select class="pj-input" [id]="f.key" (change)="addOne(f, $any($event.target))"><option value="">{{ v()[f.key].length ? L('Add another', 'మరొకటి జోడించండి') : L('Choose', 'ఎంచుకోండి') }}</option>@for (o of leftOf(f); track o.value) { <option [value]="o.value">{{ o.text }}</option> }</select>
                      @if (v()[f.key].length) { <ul class="ask-chips">@for (o of chosenOf(f); track o.value) { <li><button type="button" (click)="dropOne(f, o.value)" [attr.aria-label]="'Take off ' + o.text">{{ o.text }} <app-icon name="ri-close-line" [size]="16"></app-icon></button></li> }</ul> }
                    </pj-field>
                  }
                  @case ('tick') { <label class="pj-choice" [id]="f.key" tabindex="-1"><input type="checkbox" [checked]="v()[f.key]" (change)="set(f.key, $any($event.target).checked)" /><span>{{ f.label }}@if (f.hint) { <small class="pj-choice-help">{{ f.hint }}</small> }</span></label>@if (err(f.key)) { <p class="ask-error" role="alert">{{ err(f.key) }}</p> } }
                  @case ('files') {
                    <pj-field [label]="f.label" [hint]="uploading() ? L('Adding the file…', 'ఫైల్ జతచేస్తోంది…') : f.hint || ''" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="!!f.optional" [error]="problem() || err(f.key)"><input class="pj-input" type="file" accept="image/*,application/pdf" [id]="f.key" (change)="attach(f, $event)" /></pj-field>
                    @if (v()[f.key].length) { <ul class="ask-chips">@for (d of v()[f.key]; track d.ref) { <li><button type="button" (click)="set(f.key, without(v()[f.key], d))" [attr.aria-label]="'Take off ' + d.name">{{ d.name }} <app-icon name="ri-close-line" [size]="16"></app-icon></button></li> }</ul> }
                  }
                  @case ('mapfile') {
                    <pj-field [label]="f.label" [hint]="f.hint || ''" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="!!f.optional" [error]="fileProblem() || err(f.key)"><input class="pj-input" type="file" accept=".geojson,.json,application/geo+json,application/json" [id]="f.key" (change)="readMap(f, $any($event.target).files[0])" /></pj-field>
                    @if (v()[f.key].length; as n) { <p class="ask-read" role="status">{{ L(n + (n === 1 ? ' shape' : ' shapes') + ' read from the file', 'ఫైల్ నుండి ' + n + ' ఆకారాలు చదివాం') }}</p> }
                  }
                  @case ('proof') {
                    <pj-field [label]="f.label" [hint]="uploading() ? L('Adding the photo…', 'ఫోటో జతచేస్తోంది…') : v()[f.key].photoRef ? L('Photo added', 'ఫోటో జతచేశారు') : f.hint || ''" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="f.photo === 'optional'" [error]="problem() || err(f.key)"><input class="pj-input" type="file" accept="image/*" capture="environment" [id]="f.key" (change)="attach(f, $event)" /></pj-field>
                    <div class="ask-place" [id]="f.key + '-place'" tabindex="-1">
                      <button type="button" class="pj-btn pj-btn-secondary" (click)="locate(f)" [disabled]="locating()"><app-icon name="ri-map-pin-line" [size]="18"></app-icon> {{ v()[f.key].latitude == null ? L('Add this phone’s location', 'ఈ ఫోన్ స్థానాన్ని జతచేయండి') : L('Update the location', 'స్థానాన్ని మార్చండి') }}</button>
                      <span role="status">{{ v()[f.key].latitude == null ? '' : L('Location added', 'స్థానం జతచేశారు') }}</span>
                      @if (placeProblem() || err(f.key + '-place')) { <p class="ask-error" role="alert">{{ placeProblem() || err(f.key + '-place') }}</p> }
                    </div>
                  }
                  @case ('shape') {
                    <div class="ask-shape" [id]="f.key" tabindex="-1" role="group" [attr.aria-label]="f.label">
                      <span class="ask-shape-label">{{ f.label }}</span>@if (f.hint) { <span class="pj-field-hint">{{ f.hint }}</span> }
                      <pj-shape-map [draw]="kindOf(f)" [points]="v()[f.key]" [beside]="f.key === drawnOn() ? drawn() : []" (pointsChange)="set(f.key, $event)" [label]="f.label" [te]="!!a.te" />
                      @if (err(f.key)) { <p class="ask-error" role="alert">{{ err(f.key) }}</p> }
                    </div>
                  }
                  @default { <pj-field [label]="f.label" [hint]="f.hint || ''" [optionalText]="L('optional', 'ఐచ్ఛికం')" [optional]="!!f.optional" [error]="err(f.key)"><input class="pj-input" [type]="typeOf(f)" [attr.inputmode]="f.kind === 'number' || f.kind === 'money' ? 'decimal' : null" [attr.step]="f.kind === 'number' || f.kind === 'money' ? 'any' : null" [attr.min]="f.kind === 'text' ? null : f.min" [attr.max]="f.kind === 'text' ? null : f.max" [attr.maxlength]="f.kind === 'text' ? 200 : null" autocomplete="off" [id]="f.key" [value]="v()[f.key]" (input)="set(f.key, $any($event.target).value)" /></pj-field> }
                }
              </div>
            }
          </div>
          @if (worked(); as w) {
            <section class="ask-worked" [class.wait]="working()" aria-live="polite" [attr.aria-label]="L('What this comes to', 'మొత్తం వివరాలు')">
              <dl>@for (r of w.rows; track r.label) { <div [class.strong]="r.strong"><dt>{{ r.label }}</dt><dd>{{ r.value }}</dd></div> }</dl>
              @if (drawn().length && !drawnOn()) { <pj-shape-map [beside]="drawn()" [label]="L('What the answers draw', 'మీ జవాబుల ప్రకారం మ్యాప్')" [te]="!!a.te" /> }
              @if (w.note) { <p>{{ w.note }}</p> }
              @for (t of w.warn || []; track $index) { <p class="ask-warn"><b>{{ L('Please note', 'గమనించండి') }}:</b> {{ t }}</p> }
              @if (w.problem) { <p class="ask-error">{{ w.problem }}</p> }
            </section>
          }
          <button type="submit" hidden></button>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn" [class.pj-btn-main]="!a.danger" [class.pj-btn-danger-fill]="a.danger" (click)="save()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">{{ a.saveText }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="cancel()" [disabled]="busy()">{{ L('Go back', 'వెనుకకు') }}</button>
      </div>
    </section>
  `,
  styles: `
    .ask-title:focus { outline: none; }
    .ptx-modal-form { display: grid; gap: var(--pj-space-4); min-width: 0; }
    .ask-intro { margin: 0; }
    .ask-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr)); gap: var(--pj-space-4); align-items: end; min-width: 0; }
    .ask-grid > div { min-width: 0; }
    .ask-grid > .wide { grid-column: 1 / -1; }
    .ask-warn { margin: 0; padding: var(--pj-space-2) var(--pj-space-3); border-radius: var(--pj-radius-sm); background: var(--pj-pending-bg); color: var(--pj-pending-ink); }
    .ask-error { margin: 0; color: var(--pj-problem-ink); font-weight: var(--pj-weight-bold); }
    .ask-place { display: flex; flex-wrap: wrap; align-items: center; gap: var(--pj-space-2) var(--pj-space-3); margin-top: var(--pj-space-3); }
    .ask-place .ask-error { flex-basis: 100%; }
    .ask-shape { display: flex; flex-direction: column; gap: var(--pj-space-2); }
    .ask-shape:focus { outline: none; }
    .ask-shape-label { font-weight: var(--pj-weight-bold); }
    .ask-worked { display: flex; flex-direction: column; gap: var(--pj-space-2); padding: var(--pj-space-3) var(--pj-space-4); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); background: var(--pj-canvas); transition: opacity var(--pj-motion-fast) var(--pj-ease); }
    .ask-worked.wait { opacity: 0.6; }
    .ask-worked p, .ask-read { margin: 0; }
    .ask-worked dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr)); gap: var(--pj-space-1) var(--pj-space-5); margin: 0; }
    .ask-worked dl div { display: flex; justify-content: space-between; gap: var(--pj-space-3); min-width: 0; }
    .ask-worked dd { margin: 0; text-align: right; font-variant-numeric: tabular-nums; }
    .ask-worked .strong { font-weight: var(--pj-weight-bold); }
    .ask-chips { display: flex; flex-wrap: wrap; gap: var(--pj-space-2); margin: var(--pj-space-2) 0 0; padding: 0; list-style: none; }
    .ask-chips button { display: inline-flex; align-items: center; gap: var(--pj-space-1); min-height: var(--pj-touch-min); padding: 0 var(--pj-space-3); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-full); background: var(--pj-surface); color: var(--pj-navy); font: inherit; cursor: pointer; }
    .ask-chips button:hover { border-color: var(--pj-navy); }
  `,
})
export class AskDialogComponent implements OnInit, AfterViewInit, OnDestroy {
  private static next = 0;
  readonly id = `pj-ask-${++AskDialogComponent.next}`;
  readonly ask = input.required<Ask>();
  readonly api = input.required<RegisterApi>();
  /** What to say about what was saved, with the server's answer; null when nothing was. */
  readonly closed = output<{ text: string; answer: any } | null>();
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  readonly v = signal<AskValues>({});
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly locating = signal(false);
  readonly problem = signal('');
  readonly placeProblem = signal('');
  private readonly loaded = signal<Record<string, AskOption[] | null>>({});
  readonly shown = computed(() => askShown(this.ask(), this.v()));
  readonly worked = signal<AskPreview | null>(null);
  readonly working = signal(false);
  readonly fileProblem = signal('');
  readonly drawn = computed(() => this.worked()?.shapes || []);
  /** The question whose map shows what the answers draw; empty when none of them is asked on a map. */
  readonly drawnOn = computed(() => this.shown().find((f) => f.kind === 'shape')?.key || '');
  private timer?: ReturnType<typeof setTimeout>;
  private turn = 0;

  constructor() {
    // the price is asked for once the person pauses; an answer to older words is dropped
    effect(() => {
      const p = this.ask().preview, v = this.v();
      if (!p || !Object.keys(v).length) return;
      clearTimeout(this.timer);
      const turn = ++this.turn;
      if (!p.ready(v)) { this.worked.set(null); return; }
      this.working.set(true);
      this.timer = setTimeout(() => p.load(askBody({ ...this.ask(), body: undefined }, v)).subscribe({
        next: (w) => { if (turn === this.turn) { this.worked.set(w); this.working.set(false); } },
        error: (e) => { if (turn === this.turn) { this.worked.set({ rows: [], problem: refusalText(e) }); this.working.set(false); } },
      }), 400);
    });
  }

  ngOnDestroy(): void {
    clearTimeout(this.timer);
    this.turn++;
  }

  kindOf(f: AskField): ShapeKind {
    return shapeKindOf(f, this.v());
  }

  ngOnInit(): void {
    this.v.set(askStart(this.ask().fields));
    for (const f of this.ask().fields) {
      f.load?.().subscribe({ next: (o) => this.loaded.update((l) => ({ ...l, [f.key]: o })), error: () => this.loaded.update((l) => ({ ...l, [f.key]: null })) });
    }
  }

  ngAfterViewInit(): void {
    this.title().nativeElement.focus();
  }

  L(en: string, te: string): string {
    return this.ask().te ? te : en;
  }

  wide(f: AskField): boolean {
    return ['long', 'choice', 'many', 'tick', 'files', 'proof', 'shape', 'mapfile'].includes(f.kind);
  }

  typeOf(f: AskField): string {
    return ({ mobile: 'tel', date: 'date', moment: 'datetime-local', time: 'time', number: 'number', money: 'number' } as Record<string, string>)[f.kind] || 'text';
  }

  optionsOf(f: AskField): AskOption[] {
    return f.options || this.loaded()[f.key] || [];
  }

  hintOf(f: AskField): string {
    return f.load && this.loaded()[f.key] === null ? 'The list could not be loaded. Close this and try again.' : f.hint || '';
  }

  chosenOf(f: AskField): AskOption[] {
    return this.optionsOf(f).filter((o) => this.v()[f.key].includes(o.value));
  }

  leftOf(f: AskField): AskOption[] {
    return this.optionsOf(f).filter((o) => !this.v()[f.key].includes(o.value));
  }

  addOne(f: AskField, select: HTMLSelectElement): void {
    if (select.value) this.set(f.key, [...this.v()[f.key], select.value]);
    select.value = '';
  }

  dropOne(f: AskField, value: string): void {
    this.set(f.key, this.without(this.v()[f.key], value));
  }

  without(list: any[], x: any): any[] {
    return list.filter((y) => y !== x);
  }

  set(key: string, value: any): void {
    this.v.update((v) => ({ ...v, [key]: value }));
  }

  err(key: string): string {
    return this.errors().find((e) => e.fieldId === key)?.text || '';
  }

  async readMap(f: AskField, file?: File): Promise<void> {
    const r = file ? readShapes(await file.text()) : { features: [], problem: '' };
    this.fileProblem.set(r.problem);
    this.set(f.key, r.features);
  }

  async attach(f: AskField, ev: Event): Promise<void> {
    const el = ev.target as HTMLInputElement;
    const file = el.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.problem.set('');
    const failed = (text: string) => { this.uploading.set(false); el.value = ''; this.problem.set(`${this.L('Not added', 'జతచేయలేదు')}: ${text}`); };
    try {
      const photo = file.type.startsWith('image/');
      const blob = photo ? dataUrlToBlob(await compressPhoto(file)) : file;
      this.api().upload(blob, photo ? file.name.replace(/\.\w+$/, '') + '.jpg' : file.name).subscribe({
        next: (r) => {
          this.uploading.set(false);
          if (f.kind === 'proof') this.set(f.key, { ...this.v()[f.key], photoRef: r.ref });
          else { this.set(f.key, [...this.v()[f.key], { ref: r.ref, name: file.name }]); el.value = ''; }
        },
        error: (e) => failed(refusalText(e)),
      });
    } catch (e: any) {
      failed(e?.message || 'it could not be read.');
    }
  }

  async locate(f: AskField): Promise<void> {
    this.locating.set(true);
    this.placeProblem.set('');
    try {
      const p = await currentPosition();
      this.set(f.key, { ...this.v()[f.key], latitude: p.lat, longitude: p.lng });
    } catch (e: any) {
      this.placeProblem.set(e?.message || 'The location could not be read.');
    }
    this.locating.set(false);
  }

  save(): void {
    if (this.busy() || this.uploading()) return;
    const a = this.ask();
    this.errors.set(askProblems(a, this.v()));
    if (this.errors().length) return;
    const body = askBody(a, this.v());
    const path = typeof a.path === 'string' ? a.path : a.path(this.v());
    this.busy.set(true);
    (a.method === 'put' ? this.api().put(path, body) : this.api().post(path, body)).subscribe({
      next: (r) => { this.busy.set(false); this.closed.emit({ text: a.done ? a.done(r, this.v()) : r?.message || 'Saved.', answer: r }); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: this.shown()[0]?.key || this.id, text: `${this.L('Not saved', 'సేవ్ కాలేదు')}: ${refusalText(e)}` }]); },
    });
  }

  /** Closes this form only: without preventDefault the browser would also close a side panel it was opened from. */
  @HostListener('document:keydown.escape', ['$event'])
  escape(event: Event): void {
    event.preventDefault();
    this.cancel();
  }

  cancel(): void {
    if (!this.busy()) this.closed.emit(null);
  }
}
