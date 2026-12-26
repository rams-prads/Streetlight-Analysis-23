import { AfterViewInit, Component, ElementRef, HostListener, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { compressPhoto, dataUrlToBlob } from '../../../shared/device/device';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { refusalText } from '../../../shared/register';
import { ErrorSummaryComponent, FieldComponent, PjFormError, SkeletonComponent } from '../../../shared/ui';
import { BpmApplication, BpmUnit } from '../bpm-utils';

interface Paper { code: string; en: string; file?: boolean; needed: boolean; by: string; ref: string; fileRef: string; fileName: string }
interface Form { papers: { code: string; en: string; file?: boolean; needed: boolean }[]; uses: { code: string; en: string }[]; alreadyCertified: BpmUnit[]; certifiedSqm: number; fireNoc: boolean; days: number; builtUpSqm: number; heightM: number; floors: number; cellars: number }
interface Row { floor: string; name: string; use: string; area: string }

const floorName = (n: number) => (n < 0 ? `Cellar ${-n}` : n === 0 ? 'Ground floor' : `Floor ${n}`);

/**
 * The completion notice: what is finished (the whole building or a part of it), its height, every flat or shop with its floor
 * and area, and the safety papers. The flats go to Property Tax with the certificate, so nobody types them again.
 */
@Component({
  selector: 'app-bpm-completion',
  standalone: true,
  imports: [ErrorSummaryComponent, FieldComponent, IconComponent, SkeletonComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="cancel()"></div>
    <section class="ptx-modal bpm-wide" role="dialog" aria-modal="true" aria-labelledby="bc-title">
      <div class="ptx-modal-head"><h2 #title id="bc-title" tabindex="-1">Tell the city what is finished</h2></div>
      <div class="ptx-modal-body">
        @if (form(); as f) {
          <form class="bpm-notice" (submit)="$event.preventDefault(); save()" novalidate>
            <pj-error-summary [errors]="errors()" />
            <p class="bpm-notice-intro">The certificate is due {{ f.days }} days after this notice, once the building is inspected.@if (f.fireNoc) { The final Fire NOC is asked for by itself. }</p>
            @if (kinds().length > 1) {
              <fieldset class="pj-choices" id="kind"><legend>What is finished</legend>
                <label class="pj-choice"><input type="radio" name="kind" [checked]="kind() === 'FULL'" (change)="setKind('FULL')" /><span>The whole building</span></label>
                <label class="pj-choice"><input type="radio" name="kind" [checked]="kind() === 'PART'" (change)="setKind('PART')" /><span>A part of it<small class="pj-choice-help">A block or some floors, while the rest is still being built</small></span></label>
              </fieldset>
            }
            <div class="bpm-notice-top">
              @if (kind() === 'PART') { <pj-field label="Which part" hint="For example: Block A, or floors 0 to 2" [error]="err('part')"><input class="pj-input" id="part" maxlength="150" [value]="part()" (input)="part.set($any($event.target).value)" /></pj-field> }
              <pj-field label="Height as built (m)" [hint]="f.heightM + ' m was permitted'" [error]="err('height')"><input class="pj-input" id="height" type="number" inputmode="decimal" step="any" min="0" [value]="height()" (input)="height.set($any($event.target).value)" /></pj-field>
            </div>

            <section aria-labelledby="bc-units">
              <div class="bpm-notice-head"><h3 id="bc-units">Flats, shops and other units</h3><span>{{ total() }} of {{ left() }} sq m permitted</span></div>
              @if (f.alreadyCertified.length) { <p class="bpm-small">{{ f.certifiedSqm }} sq m already has a certificate, so leave those units out.</p> }
              @if (err('units')) { <p class="bpm-notice-bad" id="units" tabindex="-1" role="alert">{{ err('units') }}</p> }
              <div class="pj-table-wrap"><table class="pj-table bpm-units"><thead><tr><th scope="col">Floor</th><th scope="col">Name or number</th><th scope="col">Used for</th><th scope="col">Area (sq m)</th><th scope="col"><span class="pj-sr-only">Take off</span></th></tr></thead>
                <tbody>@for (u of rows(); track $index; let i = $index) {
                  <tr><td><select class="pj-input" [attr.aria-label]="'Floor of unit ' + (i + 1)" (change)="put(i, 'floor', $any($event.target).value)">@for (n of floors(); track n) { <option [value]="n" [selected]="u.floor === '' + n">{{ floorName(n) }}</option> }</select></td>
                    <td><input class="pj-input" maxlength="80" [attr.aria-label]="'Name of unit ' + (i + 1)" [value]="u.name" (input)="put(i, 'name', $any($event.target).value)" /></td>
                    <td><select class="pj-input" [attr.aria-label]="'Use of unit ' + (i + 1)" (change)="put(i, 'use', $any($event.target).value)">@for (o of f.uses; track o.code) { <option [value]="o.code" [selected]="u.use === o.code">{{ o.en }}</option> }</select></td>
                    <td><input class="pj-input" type="number" inputmode="decimal" step="any" min="0" [attr.aria-label]="'Area of unit ' + (i + 1)" [value]="u.area" (input)="put(i, 'area', $any($event.target).value)" /></td>
                    <td><button type="button" class="pj-btn pj-btn-tertiary pj-btn-icon" [disabled]="rows().length === 1" [attr.aria-label]="'Take off unit ' + (i + 1)" (click)="drop(i)"><app-icon name="ri-close-line" [size]="18"></app-icon></button></td></tr>
                }</tbody></table></div>
              <button type="button" class="pj-btn pj-btn-secondary" (click)="add()"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a unit</button>
            </section>

            <section aria-labelledby="bc-papers">
              <h3 id="bc-papers">Safety papers</h3>
              @for (p of papers(); track p.code; let i = $index) {
                <fieldset class="bpm-paper"><legend>{{ p.en }}</legend>
                  <pj-field label="Signed by" [error]="err('by' + i)"><input class="pj-input" [id]="'by' + i" maxlength="150" [value]="p.by" (input)="paper(i, { by: $any($event.target).value })" /></pj-field>
                  <pj-field label="Certificate or licence number" [error]="err('ref' + i)"><input class="pj-input" [id]="'ref' + i" maxlength="80" [value]="p.ref" (input)="paper(i, { ref: $any($event.target).value })" /></pj-field>
                  <pj-field label="Copy of it" [optional]="!p.file" [hint]="sending() === p.code ? 'Adding the file…' : p.fileName ? 'Added: ' + p.fileName : 'A photo or a PDF, up to 5 MB'" [error]="err('file' + i)"><input class="pj-input" type="file" accept="image/*,application/pdf" [id]="'file' + i" (change)="attach(i, $event)" /></pj-field>
                </fieldset>
              }
            </section>
            <button type="submit" hidden></button>
          </form>
        } @else if (failed()) { <p class="bpm-notice-bad" role="alert">{{ failed() }}</p> } @else { <pj-skeleton shape="block" height="320px" /> }
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="!form() || busy() || !!sending()" [attr.aria-busy]="busy()" (click)="save()">Send the notice</button>
        <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="cancel()">Go back</button>
      </div>
    </section>
  `,
  styles: `
    h2:focus { outline: none; }
    .bpm-notice { display: grid; gap: var(--pj-space-5); min-width: 0; }
    .bpm-notice-intro { margin: 0; }
    .bpm-notice h3 { margin: 0 0 var(--pj-space-2); font-size: var(--pj-text-lead); color: var(--pj-navy); }
    .bpm-notice section { min-width: 0; }
    .bpm-notice-top { display: grid; gap: var(--pj-space-4); grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr)); align-items: end; }
    .bpm-notice-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: var(--pj-space-2); }
    .bpm-notice-head span { font-variant-numeric: tabular-nums; color: var(--pj-slate); }
    .bpm-notice-bad { margin: 0 0 var(--pj-space-2); color: var(--pj-problem-ink); font-weight: var(--pj-weight-bold); }
    .bpm-units { min-width: 36rem; }
    .bpm-units td { padding: var(--pj-space-1) var(--pj-space-2); vertical-align: middle; }
    .bpm-units td:first-child select { min-width: 10rem; }
    .bpm-units td:nth-child(4) { width: 8rem; }
    .bpm-units td:last-child { width: 3rem; }
    .bpm-notice section > .pj-btn { margin-top: var(--pj-space-3); }
    .bpm-paper { display: grid; gap: var(--pj-space-3); grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr)); align-items: end; min-width: 0; margin: 0; padding: var(--pj-space-3) 0 var(--pj-space-4); border: 0; border-top: 1px solid var(--pj-line-soft); }
    .bpm-paper legend { float: left; width: 100%; grid-column: 1 / -1; padding: 0; font-weight: var(--pj-weight-bold); color: var(--pj-navy); }
    @media (min-width: 1024px) { .bpm-wide { width: min(60rem, 92vw); max-width: none; } }
  `,
})
export class BpmCompletionComponent implements OnInit, AfterViewInit {
  readonly a = input.required<BpmApplication>();
  readonly closed = output<{ text: string; answer: BpmApplication } | null>();
  private bpm = inject(BpmService);
  private title = viewChild.required<ElementRef<HTMLElement>>('title');
  readonly form = signal<Form | null>(null);
  readonly failed = signal('');
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly sending = signal('');
  readonly kind = signal('FULL');
  readonly part = signal('');
  readonly height = signal('');
  readonly rows = signal<Row[]>([]);
  private readonly given = signal<Paper[]>([]);
  readonly floorName = floorName;
  readonly kinds = computed(() => this.a().can?.complete || []);
  readonly papers = computed(() => this.given().filter((p) => p.needed));
  readonly floors = computed(() => { const f = this.form(); return f ? Array.from({ length: f.cellars + f.floors }, (_, i) => i - f.cellars) : []; });
  readonly total = computed(() => Math.round(this.rows().reduce((n, r) => n + (Number(r.area) || 0), 0) * 100) / 100);
  readonly left = computed(() => { const f = this.form(); return f ? Math.max(0, Math.round((f.builtUpSqm - f.certifiedSqm) * 100) / 100) : 0; });

  ngOnInit(): void {
    this.kind.set(this.kinds()[0] || 'FULL');
    this.bpm.get<Form>(`/applications/${encodeURIComponent(this.a().appNo)}/completion`).subscribe({
      next: (f) => {
        this.form.set(f);
        this.height.set(String(f.heightM));
        this.given.set(f.papers.map((p) => ({ ...p, by: '', ref: '', fileRef: '', fileName: '' })));
        this.setKind(this.kind());
      },
      error: (e) => this.failed.set(refusalText(e)),
    });
  }

  ngAfterViewInit(): void {
    this.title().nativeElement.focus();
  }

  /** The whole building starts with a unit on every floor, a part with one, so there is something to correct rather than to invent. */
  setKind(kind: string): void {
    const f = this.form();
    this.kind.set(kind);
    if (!f || this.rows().some((r) => r.name || r.area)) return;
    const done = new Set(f.alreadyCertified.map((u) => u.floorNo));
    const open = this.floors().filter((n) => n >= 0 && !done.has(n));
    const start = kind === 'FULL' && open.length ? open : [open[0] ?? 0];
    this.rows.set(start.map((n) => ({ floor: String(n), name: '', use: this.a().use, area: '' })));
  }

  put(i: number, key: keyof Row, value: string): void {
    this.rows.update((l) => l.map((r, j) => (j === i ? { ...r, [key]: value } : r)));
  }

  add(): void {
    const last = this.rows()[this.rows().length - 1];
    this.rows.update((l) => [...l, { floor: last?.floor ?? '0', name: '', use: last?.use ?? this.a().use, area: '' }]);
  }

  drop(i: number): void {
    this.rows.update((l) => l.filter((_, j) => j !== i));
  }

  paper(i: number, change: Partial<Paper>): void {
    const code = this.papers()[i].code;
    this.given.update((l) => l.map((p) => (p.code === code ? { ...p, ...change } : p)));
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  async attach(i: number, ev: Event): Promise<void> {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.sending.set(this.papers()[i].code);
    const failed = (text: string) => { this.sending.set(''); this.errors.set([{ fieldId: `file${i}`, text: `Not added: ${text}` }]); };
    try {
      const photo = file.type.startsWith('image/');
      const blob = photo ? dataUrlToBlob(await compressPhoto(file)) : file;
      this.bpm.upload(blob, photo ? file.name.replace(/\.\w+$/, '') + '.jpg' : file.name, this.a().appNo).subscribe({
        next: (r) => { this.sending.set(''); this.errors.set([]); this.paper(i, { fileRef: r.ref, fileName: file.name }); },
        error: (e) => failed(refusalText(e)),
      });
    } catch (e: any) {
      failed(e?.message || 'it could not be read.');
    }
  }

  problems(): PjFormError[] {
    const out: PjFormError[] = [];
    const add = (bad: boolean, fieldId: string, text: string) => { if (bad) out.push({ fieldId, text }); };
    add(this.kind() === 'PART' && !this.part().trim(), 'part', 'Say which part is finished');
    add(!(Number(this.height()) > 0), 'height', 'Give the height as built');
    const rows = this.rows(), names = rows.map((r) => `${r.floor}/${r.name.trim().toLowerCase()}`);
    add(rows.some((r) => !r.name.trim() || !(Number(r.area) > 0)), 'units', 'Give every unit a name and an area');
    add(new Set(names).size !== names.length && rows.every((r) => r.name.trim()), 'units', 'Two units on one floor have the same name');
    this.papers().forEach((p, i) => {
      add(p.by.trim().length < 2, `by${i}`, `${p.en}: say who signed it`);
      add(p.ref.trim().length < 2, `ref${i}`, `${p.en}: give its number`);
      add(!!p.file && !p.fileRef, `file${i}`, `${p.en}: attach a copy`);
    });
    return out;
  }

  save(): void {
    if (this.busy() || this.sending() || !this.form()) return;
    this.errors.set(this.problems());
    if (this.errors().length) return;
    this.busy.set(true);
    const body = {
      kind: this.kind(), partName: this.kind() === 'PART' ? this.part().trim() : null, heightM: Number(this.height()), units: this.rows().map((r) => ({ floorNo: Number(r.floor), name: r.name.trim(), use: r.use, areaSqm: Number(r.area) })),
      papers: this.papers().map((p) => ({ code: p.code, by: p.by.trim(), ref: p.ref.trim(), file: p.fileRef || null })),
    };
    this.bpm.post<BpmApplication>(`/applications/${encodeURIComponent(this.a().appNo)}/completion`, body).subscribe({
      next: (x) => { this.busy.set(false); this.closed.emit({ text: `The notice is in. The certificate is due in ${this.form()!.days} days, after an inspection.`, answer: x }); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'height', text: `Not sent: ${refusalText(e)}` }]); },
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
