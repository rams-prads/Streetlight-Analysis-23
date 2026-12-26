import { AfterViewInit, Component, ElementRef, HostListener, OnDestroy, OnInit, inject, input, output, signal, viewChild } from '@angular/core';
import { FncService } from '../../../core/services/fnc.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { refusalText } from '../../../shared/register';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../shared/ui';
import { FncPlanChecksComponent } from '../parts/fnc-plan-checks.component';
import { FncApplication, FncBlock, FncPlanCheck } from '../fnc-utils';

type Entry = Record<string, any>;
interface Num { key: string; label: string; needed?: boolean; whole?: boolean }

const SITE: Num[] = [{ key: 'roadWidthM', label: 'Road in front (m)' }, { key: 'gateWidthM', label: 'Gate (m)' }, { key: 'drivewayM', label: 'Driveway around the building (m)' }, { key: 'turningRadiusM', label: 'Turning radius (m)' }];
const SIZE: Num[] = [{ key: 'heightM', label: 'Height (m)', needed: true }, { key: 'floors', label: 'Floors', needed: true, whole: true }, { key: 'builtUpSqm', label: 'Built-up area (sq m)', needed: true }, { key: 'floorSqm', label: 'Largest floor (sq m)', needed: true }];
const ESCAPE: Num[] = [{ key: 'exits', label: 'Ways out of each floor', whole: true }, { key: 'staircases', label: 'Staircases', whole: true }, { key: 'stairWidthM', label: 'Width of each staircase (m)' }, { key: 'travelM', label: 'Farthest walk to a way out (m)' },
  { key: 'refugeAreas', label: 'Refuge areas', whole: true }, { key: 'fireLifts', label: 'Fire lifts', whole: true }];
const SYSTEMS = [{ key: 'hydrants', label: 'Hydrant line on every floor' }, { key: 'sprinklers', label: 'Sprinklers' }, { key: 'alarms', label: 'Fire alarms' }];

/**
 * The fire plan of a new building: the way in for a fire engine, and for every block its size, its way out and its systems. The
 * check against the National Building Code runs while the person types, so they know before they send it.
 */
@Component({
  selector: 'app-fnc-plan',
  standalone: true,
  imports: [ErrorSummaryComponent, FieldComponent, IconComponent, FncPlanChecksComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal fp-wide" role="dialog" aria-modal="true" aria-labelledby="fp-title">
      <div class="ptx-modal-head"><h2 #title id="fp-title" tabindex="-1">Fire plan of {{ a().buildingName }}</h2></div>
      <div class="ptx-modal-body fp-body">
        <form (submit)="$event.preventDefault(); save()" (input)="soon()" (change)="soon()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <fieldset><legend>The way in for a fire engine</legend>
            <div class="fp-grid">@for (f of siteFields; track f.key) { <pj-field [label]="f.label" [error]="err('s_' + f.key)"><input class="pj-input" type="number" inputmode="decimal" step="any" min="0" [id]="'s_' + f.key" [value]="site()[f.key] ?? ''" (input)="putSite(f.key, $any($event.target).value)" /></pj-field> }</div>
          </fieldset>
          @for (b of blocks(); track $index; let i = $index) {
            <fieldset><legend>{{ blocks().length > 1 ? 'Block ' + (i + 1) : 'The building' }}</legend>
              <div class="fp-name"><pj-field label="Name of the block" [error]="err('b' + i + '_name')"><input class="pj-input" maxlength="60" [id]="'b' + i + '_name'" [value]="b['name']" (input)="put(i, 'name', $any($event.target).value)" /></pj-field>
                @if (blocks().length > 1) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="drop(i)">Take it off<span class="pj-sr-only">: block {{ i + 1 }}</span></button> }</div>
              <div class="fp-grid">@for (f of numbers; track f.key) { <pj-field [label]="f.label" [error]="err('b' + i + '_' + f.key)"><input class="pj-input" type="number" [attr.inputmode]="f.whole ? 'numeric' : 'decimal'" [step]="f.whole ? 1 : 'any'" min="0" [id]="'b' + i + '_' + f.key" [value]="b[f.key] ?? ''" (input)="put(i, f.key, $any($event.target).value)" /></pj-field> }</div>
              <div class="pj-choices inline">@for (s of systems; track s.key) { <label class="pj-choice"><input type="checkbox" [checked]="b[s.key] === true" (change)="put(i, s.key, $any($event.target).checked)" /><span>{{ s.label }}</span></label> }</div>
            </fieldset>
          }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="add()"><app-icon name="ri-add-line" [size]="18"></app-icon> Add another block</button>
          <button type="submit" hidden></button>
        </form>
        <aside aria-live="polite" aria-label="Check against the building code">
          @if (checks().length) { <app-fnc-plan-checks [checks]="checks()" /> } @else { <p>Fill in each block’s size, and the check against the building code shows here.</p> }
        </aside>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()" (click)="save()">Send the fire plan</button>
        <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="cancel()">Go back</button>
      </div>
    </section>
  `,
  styles: `
    h2:focus { outline: none; }
    form { display: grid; gap: var(--pj-space-5); align-content: start; min-width: 0; }
    fieldset { display: grid; gap: var(--pj-space-3); min-width: 0; margin: 0; padding: 0 0 var(--pj-space-4); border: 0; border-bottom: 1px solid var(--pj-line-soft); }
    legend { padding: 0; margin-bottom: var(--pj-space-3); font-size: var(--pj-text-lead); font-weight: var(--pj-weight-bold); color: var(--pj-navy); }
    form > .pj-btn { justify-self: start; }
    .fp-grid { display: grid; gap: var(--pj-space-3) var(--pj-space-4); grid-template-columns: repeat(auto-fill, minmax(min(100%, 9.5rem), 1fr)); align-items: end; }
    .fp-name { display: flex; flex-wrap: wrap; gap: var(--pj-space-3); align-items: end; }
    .fp-body { display: grid; gap: var(--pj-space-5); }
    aside { min-width: 0; padding: var(--pj-space-4); border-radius: var(--pj-radius-md); background: var(--pj-canvas); }
    aside p { margin: 0; color: var(--pj-slate); }
    @media (min-width: 1024px) { .fp-wide { width: min(76rem, 94vw); max-width: none; } .fp-body { grid-template-columns: minmax(0, 1.7fr) minmax(300px, 1fr); align-items: start; } aside { position: sticky; top: 0; } }
  `,
})
export class FncPlanComponent implements OnInit, AfterViewInit, OnDestroy {
  readonly a = input.required<FncApplication>();
  readonly closed = output<{ text: string; answer: FncApplication } | null>();
  private fnc = inject(FncService);
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  readonly siteFields = SITE;
  readonly numbers = [...SIZE, ...ESCAPE];
  readonly systems = SYSTEMS;
  readonly site = signal<Entry>({});
  readonly blocks = signal<Entry[]>([]);
  readonly checks = signal<FncPlanCheck[]>([]);
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  private timer?: ReturnType<typeof setTimeout>;
  private asked = 0;

  ngOnInit(): void {
    const a = this.a(), p = a.plan;
    this.site.set({ ...(p?.site || {}) });
    this.blocks.set(p?.blocks?.length ? p.blocks.map((b) => ({ ...b })) : [{ name: 'Block A', heightM: a.heightM, floors: a.floors, builtUpSqm: a.builtUpSqm, floorSqm: Math.round((a.builtUpSqm / Math.max(1, a.floors)) * 10) / 10 }]);
    this.check();
  }

  ngAfterViewInit(): void {
    this.title().nativeElement.focus();
  }

  ngOnDestroy(): void {
    clearTimeout(this.timer);
  }

  putSite(key: string, value: any): void {
    this.site.update((s) => ({ ...s, [key]: value }));
  }

  put(i: number, key: string, value: any): void {
    this.blocks.update((l) => l.map((b, j) => (j === i ? { ...b, [key]: value } : b)));
  }

  add(): void {
    this.blocks.update((l) => [...l, { name: `Block ${String.fromCharCode(65 + (l.length % 26))}` }]);
  }

  drop(i: number): void {
    this.blocks.update((l) => l.filter((_, j) => j !== i));
    this.soon();
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  soon(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.check(), 400);
  }

  private plan() {
    const n = (v: any) => (v === '' || v == null || isNaN(Number(v)) ? null : Number(v));
    return {
      site: Object.fromEntries(SITE.map((f) => [f.key, n(this.site()[f.key])])),
      blocks: this.blocks().map((b) => ({ name: String(b['name'] || '').trim(), ...Object.fromEntries(this.numbers.map((f) => [f.key, n(b[f.key])])), ...Object.fromEntries(SYSTEMS.map((s) => [s.key, b[s.key] === true])) })) as unknown as FncBlock[],
    };
  }

  problems(): PjFormError[] {
    const out: PjFormError[] = [];
    this.blocks().forEach((b, i) => {
      if (!String(b['name'] || '').trim()) out.push({ fieldId: `b${i}_name`, text: 'Give the block a name' });
      for (const f of SIZE) if (!(Number(b[f.key]) > 0)) out.push({ fieldId: `b${i}_${f.key}`, text: `${b['name'] || 'Block ' + (i + 1)}: ${f.label.toLowerCase().replace(/ \(.*/, '')} is missing` });
      for (const f of this.numbers) if (f.whole && b[f.key] && !Number.isInteger(Number(b[f.key]))) out.push({ fieldId: `b${i}_${f.key}`, text: `${f.label}: a whole number` });
    });
    return out;
  }

  private check(): void {
    if (this.problems().length) return;
    const turn = ++this.asked;
    this.fnc.post<{ checks: FncPlanCheck[] }>(`/plan-check?occupancy=${encodeURIComponent(this.a().occupancy)}`, this.plan()).subscribe({ next: (r) => { if (turn === this.asked) this.checks.set(r.checks); }, error: () => undefined });
  }

  save(): void {
    if (this.busy()) return;
    this.errors.set(this.problems());
    if (this.errors().length) return;
    this.busy.set(true);
    this.fnc.post<FncApplication>(`/applications/${encodeURIComponent(this.a().appNo)}/plan`, this.plan()).subscribe({
      next: (x) => { this.busy.set(false); this.closed.emit({ text: x.planOk ? 'The fire plan is in and meets the building code.' : 'The fire plan is in, but some points fall short of the building code. Correct them and send it again.', answer: x }); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'b0_name', text: `Not sent: ${refusalText(e)}` }]); },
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
