import { AfterViewInit, Component, ElementRef, HostListener, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { FncService } from '../../../core/services/fnc.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { compressPhoto, currentSpot, dataUrlToBlob, metresApart } from '../../../shared/device/device';
import { refusalText } from '../../../shared/register';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../shared/ui';
import { farText } from '../fnc-safety';
import { FncCheck, FncMeasure, FncTest } from '../fnc-utils';

/** What is being looked at, and where the record goes: an application's inspection or a visit to a building. */
export interface FncInspection {
  heading: string; items: FncCheck[]; tests?: FncTest[]; lat: number | null; lng: number | null; radiusM: number; slackM: number;
  /** What the photos belong to. */
  uploadTo: string; path: string; application: boolean; /** What the person must write about, such as after a fire. */ remarkNeeded?: string;
}
interface Seen { ok: boolean | null; note: string; reading: string; photo: string }
interface Tried { ok: boolean; reading: string }

/** The figure decides where a rule sets one. */
export function measureHolds(m: FncMeasure, reading: number): boolean {
  return (m.least == null || reading >= m.least) && (m.most == null || reading <= m.most);
}

/**
 * An inspection as it is made on site: each measure is in place or not, with a figure, a note and a photo where they matter, then the
 * systems tried, photos of the building and where the phone is. What is left to answer is counted above the buttons.
 */
@Component({
  selector: 'app-fnc-inspect',
  standalone: true,
  imports: [ErrorSummaryComponent, FieldComponent, IconComponent],
  template: `
    @let x = about();
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal fi" role="dialog" aria-modal="true" aria-labelledby="fi-title">
      <div class="ptx-modal-head"><h2 #title id="fi-title" tabindex="-1">{{ x.heading }}</h2></div>
      <div class="ptx-modal-body">
        <form (submit)="$event.preventDefault(); save()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <fieldset><legend>Safety measures</legend>
            <ul class="fi-items">
              @for (c of x.items; track c.code) {
                @let s = seen()[c.code];
                <li [class.ok]="s.ok === true" [class.no]="s.ok === false" [id]="'m-' + c.code" tabindex="-1">
                  <div class="fi-line"><span [id]="'n-' + c.code">{{ c.en }}@if (c.was === false) { <small>Was not in place the last time</small> }</span>
                    <div class="fi-yes" role="radiogroup" [attr.aria-labelledby]="'n-' + c.code">
                      <button type="button" role="radio" [attr.aria-checked]="s.ok === true" (click)="put(c.code, { ok: true })"><app-icon name="ri-check-line" [size]="18"></app-icon> In place</button>
                      <button type="button" role="radio" class="bad" [attr.aria-checked]="s.ok === false" (click)="put(c.code, { ok: false })"><app-icon name="ri-close-line" [size]="18"></app-icon> Not in place</button>
                    </div></div>
                  @if (c.measure; as m) {
                    <label class="fi-read"><span>{{ m.en }} ({{ m.unit }}), {{ m.least != null ? 'at least ' + m.least : 'at most ' + m.most }}</span><input class="pj-input" type="number" inputmode="decimal" step="any" min="0" [value]="s.reading" (input)="measured(c, $any($event.target).value)" /></label>
                  }
                  @if (s.ok === false) {
                    <div class="fi-why"><input class="pj-input" maxlength="1000" placeholder="What is wrong" [attr.aria-label]="'What is wrong: ' + c.en" [value]="s.note" (input)="put(c.code, { note: $any($event.target).value })" />
                      <label class="pj-btn pj-btn-secondary fi-cam"><app-icon [name]="s.photo ? 'ri-check-line' : 'ri-camera-line'" [size]="18"></app-icon> {{ s.photo ? 'Photo added' : 'Photo' }}<input type="file" accept="image/*" capture="environment" [attr.aria-label]="'Photo: ' + c.en" (change)="photo($any($event.target), c.code)" /></label></div>
                  }
                </li>
              }
            </ul>
          </fieldset>
          @if (x.tests?.length) {
            <fieldset><legend>Systems tried in front of you</legend>
              <ul class="fi-items">@for (t of x.tests!; track t.code) {
                <li><div class="fi-line"><span>{{ t.en }}@if (t.least != null) { <small>At least {{ t.least }} {{ t.unit }}</small> }</span>
                  @if (t.least != null) { <input class="pj-input fi-num" type="number" inputmode="decimal" step="any" min="0" [attr.aria-label]="t.en + ', reading in ' + t.unit" [value]="tried()[t.code].reading" (input)="tryIt(t.code, { reading: $any($event.target).value })" /> }
                  @else { <label class="pj-choice"><input type="checkbox" [attr.aria-label]="t.en + ', works'" [checked]="tried()[t.code].ok" (change)="tryIt(t.code, { ok: $any($event.target).checked })" /><span>Works</span></label> }</div></li> }</ul>
            </fieldset>
          }
          <fieldset class="fi-proof"><legend>Proof that you were there</legend>
            <div id="fi-photos" tabindex="-1"><label class="pj-btn pj-btn-secondary fi-cam"><app-icon name="ri-camera-line" [size]="18"></app-icon> {{ photos().length ? 'Add another photo' : 'Photo of the building' }}<input type="file" accept="image/*" capture="environment" (change)="photo($any($event.target))" /></label>
              <span role="status">{{ sending() ? 'Adding the photo…' : photos().length ? photos().length + (photos().length === 1 ? ' photo' : ' photos') + ' added' : '' }}</span></div>
            <div id="fi-spot" tabindex="-1"><button type="button" class="pj-btn pj-btn-secondary" [disabled]="finding()" [attr.aria-busy]="finding()" (click)="locate()"><app-icon name="ri-map-pin-line" [size]="18"></app-icon> {{ finding() ? 'Finding you…' : spot() ? 'Find me again' : 'Add where you are' }}</button>
              <span role="status" [class.far]="far()">{{ where() }}</span></div>
          </fieldset>
          <pj-field [label]="remarkLabel()" [optional]="!mustWrite()" [error]="err('fi-remark')"><textarea class="pj-input" id="fi-remark" rows="3" maxlength="2000" [value]="remark()" (input)="remark.set($any($event.target).value)"></textarea></pj-field>
          <button type="submit" hidden></button>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || sending() > 0" [attr.aria-busy]="busy()" (click)="save()">Save the inspection</button>
        <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="cancel()">Go back</button>
        <span class="fi-left" role="status">{{ left() ? left() + ' of ' + x.items.length + ' still to mark' : missing() ? missing() + ' not in place' : 'Everything is in place' }}</span>
      </div>
    </section>
  `,
  styles: `
    h2:focus, [tabindex='-1']:focus { outline: none; }
    form { display: grid; gap: var(--pj-space-5); min-width: 0; }
    fieldset { display: grid; gap: var(--pj-space-3); min-width: 0; margin: 0; padding: 0; border: 0; }
    legend { padding: 0; margin-bottom: var(--pj-space-3); font-size: var(--pj-text-lead); font-weight: var(--pj-weight-bold); color: var(--pj-navy); }
    .fi-items { display: grid; gap: var(--pj-space-2); margin: 0; padding: 0; list-style: none; }
    .fi-items li { display: grid; gap: var(--pj-space-3); padding: var(--pj-space-3); border: 1px solid var(--pj-line-soft); border-left: 4px solid var(--pj-line); border-radius: var(--pj-radius-sm); background: var(--pj-surface); transition: border-color var(--pj-motion-fast) var(--pj-ease); }
    .fi-items li.ok { border-left-color: var(--pj-done-ink); }
    .fi-items li.no { border-left-color: var(--pj-problem-ink); background: var(--pj-problem-bg); }
    .fi-line { display: flex; flex-wrap: wrap; gap: var(--pj-space-2) var(--pj-space-4); align-items: center; justify-content: space-between; }
    .fi-line > span { flex: 1 1 14rem; min-width: 0; }
    small { display: block; color: var(--pj-slate); }
    .fi-yes { display: flex; border: 1px solid var(--pj-control-line); border-radius: var(--pj-radius-sm); overflow: hidden; background: var(--pj-surface); }
    .fi-yes button { display: inline-flex; align-items: center; gap: var(--pj-space-1); min-height: var(--pj-touch-min); padding: 0 var(--pj-space-3); border: 0; background: transparent; color: var(--pj-navy); font: inherit; cursor: pointer; white-space: nowrap; }
    .fi-yes button + button { border-left: 1px solid var(--pj-control-line); }
    .fi-yes button[aria-checked='true'] { background: var(--pj-done-ink); color: var(--pj-on-dark); }
    .fi-yes button.bad[aria-checked='true'] { background: var(--pj-problem-ink); }
    .fi-yes button:focus-visible { outline: var(--pj-focus-ring); outline-offset: -3px; }
    .fi-read { display: flex; flex-wrap: wrap; gap: var(--pj-space-2) var(--pj-space-3); align-items: center; justify-content: space-between; font-size: var(--pj-text-small); }
    .fi-read .pj-input, .fi-num { width: 8rem; }
    .fi-why { display: flex; flex-wrap: wrap; gap: var(--pj-space-2); }
    .fi-why .pj-input { flex: 1 1 14rem; }
    .fi-cam { position: relative; overflow: hidden; cursor: pointer; }
    .fi-cam input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
    .fi-cam:focus-within { outline: var(--pj-focus-ring); outline-offset: 2px; }
    .fi-proof > div { display: flex; flex-wrap: wrap; gap: var(--pj-space-2) var(--pj-space-3); align-items: center; }
    .far { color: var(--pj-problem-ink); font-weight: var(--pj-weight-bold); }
    .fi-left { margin-left: auto; align-self: center; color: var(--pj-slate); font-size: var(--pj-text-small); }
    @media (min-width: 1024px) { .fi { width: min(56rem, 92vw); max-width: none; } }
  `,
})
export class FncInspectComponent implements OnInit, AfterViewInit {
  readonly about = input.required<FncInspection>();
  readonly closed = output<{ text: string; answer: any } | null>();
  private fnc = inject(FncService);
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  readonly seen = signal<Record<string, Seen>>({});
  readonly tried = signal<Record<string, Tried>>({});
  readonly photos = signal<string[]>([]);
  readonly spot = signal<{ lat: number; lng: number; accuracyM: number } | null>(null);
  readonly remark = signal('');
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly finding = signal(false);
  readonly spotProblem = signal('');
  readonly sending = signal(0);
  readonly left = computed(() => Object.values(this.seen()).filter((s) => s.ok === null).length);
  readonly missing = computed(() => Object.values(this.seen()).filter((s) => s.ok === false).length);
  readonly onMap = computed(() => this.about().lat != null && this.about().lng != null);
  readonly away = computed(() => (this.spot() && this.onMap() ? metresApart(this.spot()!, { lat: this.about().lat!, lng: this.about().lng! }) : null));
  readonly far = computed(() => { const m = this.away(), a = this.about(); return m != null && m > a.radiusM + Math.min(this.spot()!.accuracyM, a.slackM); });
  readonly mustWrite = computed(() => this.far() || !!this.about().remarkNeeded);
  readonly remarkLabel = computed(() => this.about().remarkNeeded || (this.far() ? 'Why it is recorded from here' : 'What you saw'));
  readonly where = computed(() => {
    const m = this.away();
    if (this.spotProblem()) return this.spotProblem();
    if (!this.spot()) return '';
    return m == null ? 'Your place is added' : this.far() ? `You are ${farText(m)} from the building` : `At the building, ${farText(m)} away`;
  });

  ngOnInit(): void {
    this.seen.set(Object.fromEntries(this.about().items.map((c) => [c.code, { ok: null, note: '', reading: '', photo: '' }])));
    this.tried.set(Object.fromEntries((this.about().tests || []).map((t) => [t.code, { ok: false, reading: '' }])));
  }

  ngAfterViewInit(): void {
    this.title().nativeElement.focus();
  }

  put(code: string, more: Partial<Seen>): void {
    this.seen.update((s) => ({ ...s, [code]: { ...s[code], ...more } }));
  }

  tryIt(code: string, more: Partial<Tried>): void {
    this.tried.update((s) => ({ ...s, [code]: { ...s[code], ...more } }));
  }

  measured(c: FncCheck, value: string): void {
    this.put(c.code, value === '' ? { reading: value } : { reading: value, ok: measureHolds(c.measure!, Number(value)) });
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  async photo(box: HTMLInputElement, code = ''): Promise<void> {
    const file = box.files?.[0];
    box.value = '';
    if (!file) return;
    this.sending.update((n) => n + 1);
    const done = () => this.sending.update((n) => n - 1);
    const failed = (text: string) => { done(); this.errors.set([{ fieldId: code ? 'm-' + code : 'fi-photos', text }]); };
    try {
      const blob = dataUrlToBlob(await compressPhoto(file));
      this.fnc.upload(blob, file.name.replace(/\.\w+$/, '') + '.jpg', this.about().uploadTo).subscribe({ next: (r) => { done(); code ? this.put(code, { photo: r.ref }) : this.photos.update((l) => [...l, r.ref]); }, error: (e) => failed(refusalText(e)) });
    } catch (e: any) {
      failed(e?.message || 'The photo could not be read.');
    }
  }

  async locate(): Promise<void> {
    this.finding.set(true);
    this.spotProblem.set('');
    try {
      this.spot.set(await currentSpot());
    } catch (e: any) {
      this.spotProblem.set(e?.message || 'Your place could not be read.');
    }
    this.finding.set(false);
  }

  problems(): PjFormError[] {
    const a = this.about(), s = this.seen(), out: PjFormError[] = [];
    const open = a.items.filter((c) => s[c.code].ok === null);
    if (open.length > 3) out.push({ fieldId: 'm-' + open[0].code, text: `${open.length} measures are not marked yet. The first is: ${open[0].en}` });
    for (const c of a.items) {
      if (s[c.code].ok === null) { if (open.length <= 3) out.push({ fieldId: 'm-' + c.code, text: `Mark whether this is in place: ${c.en}` }); }
      else if (c.measure && s[c.code].ok && s[c.code].reading === '') out.push({ fieldId: 'm-' + c.code, text: `Give the figure you measured: ${c.measure.en.toLowerCase()}` });
    }
    if (this.onMap() && !this.photos().length) out.push({ fieldId: 'fi-photos', text: 'Take a photo of the building' });
    if (this.onMap() && !this.spot()) out.push({ fieldId: 'fi-spot', text: 'Add where you are' });
    if (this.mustWrite() && this.remark().trim().length < (a.remarkNeeded ? 10 : 1)) out.push({ fieldId: 'fi-remark', text: a.remarkNeeded ? 'Write what you found, in 10 letters or more' : 'Write why it is recorded from here' });
    return out;
  }

  save(): void {
    if (this.busy() || this.sending()) return;
    this.errors.set(this.problems());
    if (this.errors().length) return;
    const a = this.about(), num = (v: string) => (v === '' ? null : Number(v));
    const found = Object.fromEntries(Object.entries(this.seen()).map(([k, s]) => [k, { ok: s.ok, note: s.note.trim() || null, reading: num(s.reading), photo: s.photo || null }]));
    const body: any = { found, photos: this.photos(), spot: this.spot(), remark: this.remark().trim() || null };
    if (a.application) {
      Object.assign(body, { action: 'INSPECT', checklist: Object.fromEntries(Object.entries(this.seen()).map(([k, s]) => [k, s.ok === true])) });
      if (a.tests?.length) body.tests = Object.fromEntries(Object.entries(this.tried()).map(([k, t]) => [k, { ok: t.ok, reading: num(t.reading) }]));
    }
    this.busy.set(true);
    this.fnc.post(a.path, body).subscribe({
      next: (answer) => this.closed.emit({ text: this.missing() ? `Saved: ${this.missing()} not in place.` : 'Saved: every safety measure is in place.', answer }),
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'fi-title', text: refusalText(e) }]); },
    });
  }

  @HostListener('document:keydown.escape', ['$event'])
  escape(event: Event): void {
    event.preventDefault();
    this.cancel();
  }

  cancel(): void {
    if (!this.busy()) this.closed.emit(null);
  }
}
