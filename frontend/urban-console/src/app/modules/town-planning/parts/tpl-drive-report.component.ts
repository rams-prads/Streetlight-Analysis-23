import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TplDrive, TplDriveResult } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { compressPhoto, dataUrlToBlob } from '../../../shared/device/device';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchPhotoComponent } from '../../user-charges/parts/uch-parts';

export interface DriveGood { item: string; quantity: string; photoRef: string | null }
/** What the team writes down at one case. */
export interface DriveLine { caseNo: string; title: string; person: string | null; result: TplDriveResult | ''; cost: string; note: string; goods: DriveGood[] }

export const DRIVE_RESULT: { value: TplDriveResult; text: string }[] = [{ value: 'REMOVED', text: 'The city removed it' }, { value: 'OWNER', text: 'The owner had removed it' }, { value: 'NOT_DONE', text: 'Not removed' }];

export const linesOf = (d: Pick<TplDrive, 'list'>): DriveLine[] => d.list.map((c) => ({ caseNo: c.caseNo, title: c.title, person: c.person, result: '', cost: String(c.usualCost ?? ''), note: '', goods: [] }));

/** What is still missing, by field: `result-0`, `cost-0`, `note-0`, `item-0-1`, `quantity-0-1`, `kept`, `photos`. */
export function reportProblems(lines: DriveLine[], photos: string[], keptAt: string): Record<string, string> {
  const out: Record<string, string> = {};
  lines.forEach((l, i) => {
    if (!l.result) out[`result-${i}`] = 'Choose what happened here';
    if (l.result === 'NOT_DONE' && l.note.trim().length < 5) out[`note-${i}`] = 'Say why it was not removed';
    if (l.result !== 'REMOVED') return;
    if (!/^\d+(\.\d{1,2})?$/.test(l.cost.trim())) out[`cost-${i}`] = 'Enter the cost in rupees, or 0';
    l.goods.forEach((g, j) => {
      if (g.item.trim().length < 2) out[`item-${i}-${j}`] = 'Say what it is';
      if (!/^[1-9]\d{0,4}$/.test(g.quantity.trim())) out[`quantity-${i}-${j}`] = 'Enter how many';
    });
  });
  if (tookGoods(lines) && keptAt.trim().length < 3) out['kept'] = 'Say where the goods are kept';
  if (!photos.length) out['photos'] = 'Add a photo of the place after clearing';
  return out;
}

export const tookGoods = (lines: DriveLine[]): boolean => lines.some((l) => l.result === 'REMOVED' && l.goods.length > 0);

export function reportBody(lines: DriveLine[], photos: string[], keptAt: string, note: string) {
  return {
    results: lines.map((l) => ({ caseNo: l.caseNo, result: l.result, cost: l.result === 'REMOVED' ? l.cost.trim() : null, note: l.note.trim() || null, goods: l.result === 'REMOVED' ? l.goods.map((g) => ({ item: g.item.trim(), quantity: Number(g.quantity), photoRef: g.photoRef })) : [] })),
    photos, keptAt: tookGoods(lines) ? keptAt.trim() : null, note: note.trim() || null,
  };
}

/** The report of a removal drive, filled in on the street: what happened at each case, what it cost, what was taken and where it is kept. */
@Component({
  selector: 'app-tpl-drive-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent, UchPhotoComponent],
  template: `
    <form class="uch-card tpl-report" aria-labelledby="dr-h" (submit)="$event.preventDefault(); send()" novalidate>
      <div class="uch-block-head"><h2 id="dr-h">Report the drive</h2><p class="ptx-muted" role="status">{{ told() }} of {{ lines().length }} told</p></div>
      @for (l of lines(); track l.caseNo; let i = $index) {
        <fieldset class="tpl-report-case">
          <legend><b>{{ l.title }}</b><small>{{ l.person || 'Owner not known' }}, {{ l.caseNo }}</small></legend>
          <div class="tpl-report-pick" role="radiogroup" [attr.aria-label]="'What happened at ' + l.title" [id]="'result-' + i" tabindex="-1">
            @for (r of results; track r.value) { <label class="pj-choice"><input type="radio" [name]="'result-' + i" [value]="r.value" [checked]="l.result === r.value" (change)="set(i, { result: r.value })" /><span>{{ r.text }}</span></label> }
          </div>
          @if (err('result-' + i)) { <p class="tpl-report-error" role="alert">{{ err('result-' + i) }}</p> }
          @if (l.result === 'REMOVED') {
            <div class="tpl-report-row"><pj-field label="Cost of removing it (₹)" hint="The owner is asked to pay it" [error]="err('cost-' + i)"><input class="pj-input" [id]="'cost-' + i" [name]="'cost-' + i" inputmode="decimal" [ngModel]="l.cost" (ngModelChange)="set(i, { cost: $event })" /></pj-field></div>
            @for (g of l.goods; track $index; let j = $index) {
              <div class="tpl-report-good">
                <pj-field label="What was taken" [error]="err('item-' + i + '-' + j)"><input class="pj-input" [id]="'item-' + i + '-' + j" [name]="'item-' + i + '-' + j" [ngModel]="g.item" (ngModelChange)="setGood(i, j, { item: $event })" /></pj-field>
                <pj-field label="How many" [error]="err('quantity-' + i + '-' + j)"><input class="pj-input" [id]="'quantity-' + i + '-' + j" [name]="'quantity-' + i + '-' + j" inputmode="numeric" [ngModel]="g.quantity" (ngModelChange)="setGood(i, j, { quantity: $event })" /></pj-field>
                <label class="pj-btn pj-btn-secondary tpl-report-file"><app-icon name="ri-camera-line" [size]="18"></app-icon> {{ g.photoRef ? 'Change the photo' : 'Add a photo' }}<input type="file" accept="image/*" capture="environment" class="pj-sr-only" (change)="shoot($event, i, j)" /></label>
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="dropGood(i, j)">Take off<span class="pj-sr-only"> {{ g.item || 'this item' }}</span></button>
                @if (g.photoRef) { <div class="tpl-photos"><app-uch-photo [ref]="g.photoRef" [alt]="'Photo of ' + (g.item || 'the goods')" /></div> }
              </div>
            }
            <button type="button" class="pj-btn pj-btn-tertiary tpl-add" (click)="addGood(i)"><app-icon name="ri-add-line" [size]="18"></app-icon> {{ l.goods.length ? 'Add another item' : 'Goods were taken away' }}</button>
          }
          @if (l.result) { <pj-field [label]="l.result === 'NOT_DONE' ? 'Why it was not removed' : 'Note'" [optional]="l.result !== 'NOT_DONE'" [error]="err('note-' + i)"><textarea class="pj-input" rows="2" [id]="'note-' + i" [name]="'note-' + i" [ngModel]="l.note" (ngModelChange)="set(i, { note: $event })"></textarea></pj-field> }
        </fieldset>
      }
      @if (goods()) { <pj-field label="Where the goods are kept" hint="The owner collects them from here" [error]="err('kept')"><input class="pj-input" id="kept" name="kept" [ngModel]="keptAt()" (ngModelChange)="keptAt.set($event)" /></pj-field> }
      <div class="tpl-report-photos" id="photos" tabindex="-1"><h3>Photos after clearing</h3>
        @if (err('photos')) { <p class="tpl-report-error" role="alert">{{ err('photos') }}</p> }
        <div class="tpl-photos">@for (p of photos(); track p) { <div class="tpl-report-shot"><app-uch-photo [ref]="p" alt="Photo after clearing" /><button type="button" class="pj-btn pj-btn-tertiary" (click)="dropPhoto(p)">Take off<span class="pj-sr-only"> this photo</span></button></div> }</div>
        @if (photos().length < 10) { <label class="pj-btn pj-btn-secondary tpl-report-file"><app-icon name="ri-camera-line" [size]="18"></app-icon> {{ adding() ? 'Adding the photo…' : 'Add a photo' }}<input type="file" accept="image/*" capture="environment" class="pj-sr-only" [disabled]="adding()" (change)="shoot($event)" /></label> }
      </div>
      <pj-field label="Note on the day" [optional]="true"><textarea class="pj-input" rows="2" name="day" [ngModel]="note()" (ngModelChange)="note.set($event)"></textarea></pj-field>
      @if (problem()) { <p class="tpl-report-error" role="alert">{{ problem() }}</p> }
      <div class="pj-btn-row tpl-report-foot"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || adding()" [attr.aria-busy]="busy()">Send the report</button><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)">Not now</button></div>
    </form>
  `,
})
export class TplDriveReportComponent implements OnInit {
  readonly drive = input.required<TplDrive>();
  /** What the server said once it was sent, or nothing when it was left. */
  readonly closed = output<string | null>();
  private api = inject(TplService);
  readonly results = DRIVE_RESULT;
  readonly lines = signal<DriveLine[]>([]);
  readonly photos = signal<string[]>([]);
  readonly keptAt = signal('');
  readonly note = signal('');
  readonly adding = signal(false);
  readonly busy = signal(false);
  readonly tried = signal(false);
  readonly problem = signal('');
  readonly told = computed(() => this.lines().filter((l) => l.result).length);
  readonly goods = computed(() => tookGoods(this.lines()));
  private readonly wrong = computed(() => reportProblems(this.lines(), this.photos(), this.keptAt()));

  ngOnInit(): void {
    this.lines.set(linesOf(this.drive()));
  }

  err(key: string): string {
    return this.tried() ? this.wrong()[key] || '' : '';
  }

  set(i: number, change: Partial<DriveLine>): void {
    this.lines.update((all) => all.map((l, k) => (k === i ? { ...l, ...change } : l)));
  }

  setGood(i: number, j: number, change: Partial<DriveGood>): void {
    this.set(i, { goods: this.lines()[i].goods.map((g, k) => (k === j ? { ...g, ...change } : g)) });
  }

  addGood(i: number): void {
    this.set(i, { goods: [...this.lines()[i].goods, { item: '', quantity: '1', photoRef: null }] });
    setTimeout(() => document.getElementById(`item-${i}-${this.lines()[i].goods.length - 1}`)?.focus());
  }

  dropGood(i: number, j: number): void {
    this.set(i, { goods: this.lines()[i].goods.filter((_, k) => k !== j) });
  }

  dropPhoto(ref: string): void {
    this.photos.update((all) => all.filter((p) => p !== ref));
  }

  /** A photo of one item taken away, or of the whole place. */
  async shoot(e: Event, i?: number, j?: number): Promise<void> {
    const el = e.target as HTMLInputElement, file = el.files?.[0];
    if (!file) return;
    this.adding.set(true);
    this.problem.set('');
    const failed = (text: string) => { this.adding.set(false); this.problem.set(`The photo was not added: ${text}`); };
    try {
      const blob = dataUrlToBlob(await compressPhoto(file));
      this.api.upload(blob, `${file.name.replace(/\.\w+$/, '')}.jpg`).subscribe({
        next: (r) => { this.adding.set(false); if (i == null) this.photos.update((all) => (all.includes(r.ref) ? all : [...all, r.ref])); else this.setGood(i, j!, { photoRef: r.ref }); },
        error: (x) => failed(refusalText(x)),
      });
    } catch (x: any) {
      failed(x?.message || 'try another one');
    }
    el.value = '';
  }

  send(): void {
    if (this.busy() || this.adding()) return;
    this.tried.set(true);
    this.problem.set('');
    const first = Object.keys(this.wrong())[0];
    if (first) { setTimeout(() => document.getElementById(first)?.focus()); return; }
    this.busy.set(true);
    this.api.post<{ message: string }>(`/drives/${encodeURIComponent(this.drive().driveNo)}/report`, reportBody(this.lines(), this.photos(), this.keptAt(), this.note())).subscribe({
      next: (r) => { this.busy.set(false); this.closed.emit(r.message); },
      error: (x) => { this.busy.set(false); this.problem.set(refusalText(x)); },
    });
  }
}
