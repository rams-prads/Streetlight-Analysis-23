import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlApplication, TrlChangeQuote, TrlMyLicence, TrlPlace, TrlPortalTrade, TrlSpotGiven, TrlSpotKind } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { ConfirmationComponent, FieldComponent, PjPage, SidePanelComponent } from '../../../../shared/ui';
import { TrlSpotComponent, spotProblem } from '../../shared/trl-spot.component';
import { rupees } from '../../shared/trl-total.component';
import { errorText } from '../../trl-utils';

type Kind = 'CHANGE' | 'SHIFT' | 'SURRENDER';
const KINDS: { kind: Kind; title: string; text: string }[] = [
  { kind: 'CHANGE', title: 'Change the trade, area, floor, name or owner', text: 'Decided within 7 days. Only a higher fee this year is asked for.' },
  { kind: 'SHIFT', title: 'Move to another place', text: 'Decided within 7 days. The licence keeps its number.' },
  { kind: 'SURRENDER', title: 'Close the trade and give up the licence', text: 'Done within 3 days. A part year is not refunded.' },
];

/**
 * Change, move or close a licence (TRL-T08, T09, T11). The form starts from the licence as it is, so nothing is typed twice;
 * the licensing section decides, and a change that costs more this year asks only the difference.
 */
@Component({
  selector: 'app-trl-change',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, FieldComponent, SidePanelComponent, TrlSpotComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" heading="Change, move or close" (closed)="closed.emit()">
      @if (sent(); as s) {
        <pj-confirmation heading="Application sent" refLabel="Application number" [reference]="s.application.applicationNo"><p>{{ s.message }}</p></pj-confirmation>
      } @else if (licence(); as l) {
        <form class="pj-form-stack trl-change-form" id="trl-change-form" (submit)="$event.preventDefault(); send()" novalidate>
          <p class="trl-note">{{ l.name }}, licence <span class="pj-mono">{{ l.licenceNo }}</span>, {{ l.place }}.</p>
          <div class="trl-choices">
            @for (k of kinds; track k.kind) {
              <button type="button" class="trl-choice-card" [attr.aria-pressed]="kind() === k.kind" (click)="setKind(k.kind)"><b>{{ k.title }}</b><small>{{ k.text }}</small></button>
            }
          </div>

          @if (kind() === 'CHANGE') {
            <div class="trl-grid2">
              <pj-field label="Trade">
                <select class="pj-input" name="trade" [(ngModel)]="form.categoryId" (ngModelChange)="requote()">
                  @for (t of trades(); track t.id) { <option [value]="t.id">{{ t.name }}</option> }
                </select>
              </pj-field>
              <pj-field label="Name on the signboard"><input class="pj-input" name="sign" maxlength="200" [(ngModel)]="form.tradeName" /></pj-field>
              @if (basis() === 'PER_UNIT') {
                <pj-field [label]="'Number of ' + (unit() || 'unit') + 's'"><input class="pj-input short" type="number" min="1" name="units" [(ngModel)]="form.units" (ngModelChange)="requote()" /></pj-field>
              } @else {
                <pj-field label="Area used, in sq ft"><input class="pj-input short" type="number" min="1" name="area" [(ngModel)]="form.area" (ngModelChange)="requote()" /></pj-field>
              }
              <pj-field label="Owner or partners" hint="As they will appear on the licence"><input class="pj-input" name="owner" maxlength="150" [(ngModel)]="form.ownerName" /></pj-field>
            </div>
            @if (part() || floors().length > 1) { <app-trl-spot [kinds]="spotKinds()" [floors]="floors()" [part]="part()" [(value)]="spot" /> }
          } @else if (kind() === 'SHIFT') {
            <pj-field label="Property number of the new place" hint="From its property tax bill">
              <div class="trl-inline">
                <input class="pj-input short" name="prop" maxlength="60" autocomplete="off" [(ngModel)]="form.propertyNumber" (keydown.enter)="$event.preventDefault(); find()" />
                <button type="button" class="pj-btn pj-btn-secondary" (click)="find()">Find the property</button>
              </div>
            </pj-field>
            @if (place(); as p) {
              <p class="trl-note">{{ p.doorNo ? p.doorNo + ', ' : '' }}{{ p.address }}; {{ p.builtSqft.toLocaleString('en-IN') }} sq ft built{{ p.yours ? '; yours' : '' }}.</p>
              <div class="trl-grid2">
                <pj-field label="Area used there, in sq ft"><input class="pj-input short" type="number" min="1" name="sarea" [(ngModel)]="form.area" (ngModelChange)="requote()" /></pj-field>
                <pj-field label="Width of the road in front, in feet"><input class="pj-input short" type="number" min="1" name="swidth" [(ngModel)]="form.width" (ngModelChange)="requote()" /></pj-field>
              </div>
              @if (part() || floors().length > 1) { <app-trl-spot [kinds]="spotKinds()" [floors]="floors()" [part]="part()" [(value)]="spot" /> }
              @if (!p.yours) {
                <label class="pj-btn pj-btn-secondary trl-file-btn">Attach the rent agreement and the owner's consent<input type="file" accept=".pdf,image/*" multiple (change)="attach($event)" /></label>
                @if (docs().length) { <ul class="trl-doc-list">@for (d of docs(); track d.ref) { <li>{{ d.name }}</li> }</ul> }
              }
            }
          } @else {
            <pj-field label="The day the trade closed" hint="Up to 30 days ago"><input class="pj-input short" type="date" name="closeFrom" [max]="today()" [(ngModel)]="form.closeFrom" /></pj-field>
          }

          <pj-field label="What changes, and why" hint="The licensing section reads this first"><textarea class="pj-input" name="note" rows="3" maxlength="1000" [(ngModel)]="form.note"></textarea></pj-field>
          @if (quote(); as q) {
            @if (kind() !== 'SURRENDER') {
              <p class="trl-how" [class.fast]="!q.extra">{{ q.extra ? 'The new fee for the year is ' + money(q.newFee) + '. ' + money(q.paidThisYear) + ' is paid already, so ' + money(q.extra) + ' more is asked once approved.'
                : 'It costs nothing more this year.' }}</p>
            }
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </form>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!sent()) { <button type="submit" form="trl-change-form" class="pj-btn pj-btn-main" [disabled]="busy()">Send the application</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlChangeComponent {
  readonly open = input(false);
  readonly licence = input<TrlMyLicence | null>(null);
  readonly closed = output<void>();
  readonly done = output<void>();
  private trl = inject(TrlService);
  readonly kinds = KINDS;
  readonly kind = signal<Kind>('CHANGE');
  readonly trades = signal<TrlPortalTrade[]>([]);
  readonly place = signal<TrlPlace | null>(null);
  readonly docs = signal<{ name: string; ref: string }[]>([]);
  readonly quote = signal<TrlChangeQuote | null>(null);
  readonly sent = signal<{ application: TrlApplication; message: string } | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly money = rupees;
  readonly spotKinds = signal<TrlSpotKind[]>([]);
  readonly spot = signal<TrlSpotGiven | null>(null);
  readonly floors = signal<number[]>([]);
  /** The licence is for a part of a building, such as an ATM or a tower. */
  readonly part = computed(() => !!this.licence()?.spot && this.licence()!.spot!.kind !== 'WHOLE');
  readonly today = signal(new Date().toISOString().slice(0, 10));
  form = { categoryId: '', tradeName: '', area: null as number | null, units: null as number | null, width: null as number | null, ownerName: '',
           propertyNumber: '', closeFrom: '', note: '' };
  private timer?: ReturnType<typeof setTimeout>;

  readonly trade = computed(() => this.trades().find((t) => t.id === this.formCategory()) ?? null);
  private readonly formCategory = signal('');
  readonly basis = computed(() => this.trade()?.basis ?? 'AREA_ROAD');
  readonly unit = computed(() => this.trade()?.unit ?? null);

  constructor() {
    effect(() => {
      const open = this.open();
      const l = this.licence();
      untracked(() => {
        if (!open || !l) return;
        this.sent.set(null);
        this.problem.set('');
        this.place.set(null);
        this.docs.set([]);
        this.quote.set(null);
        this.kind.set('CHANGE');
        this.form = { categoryId: l.categoryId, tradeName: l.name, area: l.areaSqft, units: l.units, width: l.roadWidthFt, ownerName: l.ownerName,
                      propertyNumber: '', closeFrom: this.today(), note: '' };
        this.formCategory.set(l.categoryId);
        this.home(l);
        if (!this.spotKinds().length) this.trl.get<{ spotKinds: TrlSpotKind[] }>('/portal/setup').subscribe((s) => this.spotKinds.set(s.spotKinds));
        this.trl.get<PjPage<TrlPortalTrade>>('/portal/trades', { limit: 100 }).subscribe((p) => {
          this.trades.set(p.items);
          // a trade no longer offered on the portal falls back to the list's own choice
          if (!p.items.some((t) => t.id === this.form.categoryId)) this.form.categoryId = p.items.find((t) => t.name === l.trade)?.id ?? '';
          this.formCategory.set(this.form.categoryId);
        });
      });
    });
  }

  /** The floors of the building the licence is in now, and the place it has there. */
  private home(l: TrlMyLicence): void {
    this.floors.set([]);
    this.spot.set(l.spot ? { kind: l.spot.kind, floorNo: l.spot.floorNo, onRoof: l.spot.onRoof } : null);
    if (l.propertyUpin) this.trl.get<TrlPlace>('/portal/property', { number: l.propertyUpin }).subscribe({ next: (p) => this.floors.set(p.floorNos ?? []), error: () => undefined });
  }

  setKind(k: Kind): void {
    this.kind.set(k);
    if (k === 'CHANGE') this.home(this.licence()!);
    this.quote.set(null);
    this.problem.set('');
    if (k !== 'SURRENDER') this.requote();
  }

  find(): void {
    const no = this.form.propertyNumber.trim();
    if (no.length < 3) return this.problem.set('Type the property number from the property tax bill.');
    this.trl.get<TrlPlace>('/portal/property', { number: no }).subscribe({
      next: (p) => {
        this.place.set(p);
        this.floors.set(p.floorNos ?? []);
        this.spot.set(this.part() ? { kind: this.licence()!.spot!.kind, onRoof: this.licence()!.spot!.onRoof, floorNo: null } : null);
        this.problem.set('');
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  attach(event: Event): void {
    for (const file of Array.from((event.target as HTMLInputElement).files ?? [])) {
      this.trl.upload(file).subscribe({
        next: (r) => this.docs.update((d) => [...d, { name: "Rent agreement and owner's consent", ref: r.ref }]),
        error: (e) => this.problem.set(errorText(e)),
      });
    }
    (event.target as HTMLInputElement).value = '';
  }

  requote(): void {
    this.formCategory.set(this.form.categoryId);
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      const l = this.licence();
      if (!l) return;
      this.trl.get<TrlChangeQuote>(`/portal/licences/${encodeURIComponent(l.licenceNo)}/change-quote`, {
        kind: this.kind(), categoryId: this.form.categoryId || undefined, area: this.form.area || undefined, units: this.form.units || undefined,
        width: this.form.width || undefined,
      }).subscribe({ next: (q) => this.quote.set(q), error: () => this.quote.set(null) });
    }, 300);
  }

  send(): void {
    const l = this.licence();
    if (!l) return;
    if (this.form.note.trim().length < 10) return this.problem.set('Say what changes and why, in a sentence or two.');
    const k = this.kind();
    const place = k === 'SURRENDER' ? '' : spotProblem(this.spot(), this.part());
    if (place) return this.problem.set(place);
    const body: Record<string, unknown> = { kind: k, spot: k === 'SURRENDER' ? null : this.spot(), note: this.form.note.trim(), documents: this.docs() };
    if (k === 'CHANGE') {
      Object.assign(body, { categoryId: this.form.categoryId || null, tradeName: this.form.tradeName.trim() || null, ownerName: this.form.ownerName.trim() || null,
                            areaSqft: this.form.area || null, units: this.form.units || null });
    } else if (k === 'SHIFT') {
      if (!this.place()) return this.problem.set('Find the new place by its property number.');
      Object.assign(body, { propertyNumber: this.place()!.upin, tenure: this.place()!.yours ? 'OWN' : 'RENT', areaSqft: this.form.area || null,
                            roadWidthFt: this.form.width || null });
    } else {
      body['closeFrom'] = this.form.closeFrom || this.today();
    }
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ application: TrlApplication; message: string }>(`/portal/licences/${encodeURIComponent(l.licenceNo)}/changes`, body).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.sent.set(r);
        this.done.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
