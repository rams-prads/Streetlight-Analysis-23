import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlVendAction, TrlVendHere, TrlZone } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

type Kind = 'WARNING' | 'FINE' | 'SEIZURE';

/**
 * A warning, a fine or a seizure in the street (TRL-T26). A fine is one the scheme sets; seized goods are listed one per line,
 * and the list is the vendor's receipt for them. Goods that spoil go back the same day.
 */
@Component({
  selector: 'app-trl-vend-action',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Record an action in the street" (closed)="closed.emit()">
      @if (done(); as d) {
        <pj-confirmation [heading]="d.action.kindText + ' recorded'" refLabel="Record" [reference]="d.action.refNo"><p>{{ d.message }}</p></pj-confirmation>
      } @else {
        <form class="pj-form-stack" id="trl-vend-action-form" (submit)="$event.preventDefault(); send()" novalidate>
          <fieldset class="trl-fieldset">
            <legend>What happened</legend>
            <label class="pj-choice"><input type="radio" name="kind" value="WARNING" [(ngModel)]="kind" /><span>A written warning</span></label>
            <label class="pj-choice"><input type="radio" name="kind" value="FINE" [(ngModel)]="kind" /><span>A fine</span></label>
            <label class="pj-choice"><input type="radio" name="kind" value="SEIZURE" [(ngModel)]="kind" /><span>Goods seized</span></label>
          </fieldset>
          <div class="trl-attach">
            <button type="button" class="pj-btn pj-btn-tertiary" [disabled]="locating()" (click)="locate()">
              {{ locating() ? 'Finding you…' : at() ? 'Place recorded' : 'Record where I am' }}</button>
            @if (here(); as h) {
              @for (n of h.notes; track n) { <p class="trl-note" role="status">{{ n }}</p> }
            }
          </div>
          <div class="trl-grid2">
            <pj-field label="Certificate or survey number" hint="Leave empty for a vendor not counted in the survey">
              <input class="pj-input" name="vendor" maxlength="30" autocomplete="off" [(ngModel)]="vendor" /></pj-field>
            @if (!vendor.trim()) {
              <pj-field label="Vendor's name"><input class="pj-input" name="vname" maxlength="150" [(ngModel)]="vendorName" /></pj-field>
            }
            <pj-field label="Zone">
              <select class="pj-input" name="zone" [(ngModel)]="zoneId">
                <option value="">Not in a zone</option>
                @for (z of zones(); track z.id) { <option [value]="z.id">{{ z.name }}</option> }
              </select>
            </pj-field>
            <pj-field label="Where" hint="Such as the spot or the landmark"><input class="pj-input" name="place" maxlength="200" [(ngModel)]="place" /></pj-field>
          </div>
          @if (kind === 'FINE') {
            <pj-field label="Reason">
              <select class="pj-input" name="fine" [(ngModel)]="fineCode">
                <option value="">Choose the reason</option>
                @for (f of fines(); track f.code) { <option [value]="f.code">{{ f.reason }}, {{ money(f.amount) }}</option> }
              </select>
            </pj-field>
          } @else {
            <pj-field label="Reason"><input class="pj-input" name="reason" maxlength="200" [(ngModel)]="reason" /></pj-field>
          }
          @if (kind === 'SEIZURE') {
            <pj-field label="Goods seized" hint="One item per line: the list is the vendor's receipt">
              <textarea class="pj-input" name="items" rows="3" [(ngModel)]="items"></textarea>
            </pj-field>
            <label class="pj-choice"><input type="checkbox" name="perishable" [(ngModel)]="perishable" /><span>The goods spoil, such as fruit or vegetables: they go back today</span></label>
          }
          <pj-field label="Note" hint="Optional"><textarea class="pj-input" name="note" rows="2" maxlength="1000" [(ngModel)]="note"></textarea></pj-field>
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </form>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!done()) { <button type="submit" form="trl-vend-action-form" class="pj-btn pj-btn-main" [disabled]="busy()">Record it</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlVendActionComponent {
  readonly open = input(false);
  readonly zones = input<TrlZone[]>([]);
  /** A position and vendor handed over by the City Map ("What applies here"). */
  readonly start = input<{ lat: number; lng: number; vendor: string } | null>(null);
  readonly closed = output<void>();
  readonly saved = output<void>();
  private trl = inject(TrlService);
  readonly fines = signal<{ code: string; reason: string; amount: number }[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal<{ action: TrlVendAction; message: string } | null>(null);
  readonly money = moneyWhole;
  readonly at = signal<{ latitude: number; longitude: number; accuracyM: number | null } | null>(null);
  readonly here = signal<TrlVendHere | null>(null);
  readonly locating = signal(false);
  kind: Kind = 'WARNING';
  vendor = '';
  vendorName = '';
  zoneId = '';
  place = '';
  fineCode = '';
  reason = '';
  items = '';
  perishable = false;
  note = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.done.set(null);
        this.problem.set('');
        this.kind = 'WARNING';
        this.vendor = this.vendorName = this.zoneId = this.place = this.fineCode = this.reason = this.items = this.note = '';
        this.perishable = false;
        this.at.set(null);
        this.here.set(null);
        const from = this.start();
        if (from) {
          this.vendor = from.vendor;
          this.at.set({ latitude: from.lat, longitude: from.lng, accuracyM: null });
          this.ask();
        }
        if (!this.fines().length) this.trl.get<{ fines: { code: string; reason: string; amount: number }[] }>('/vending/fines').subscribe((f) => this.fines.set(f.fines));
      });
    });
  }

  locate(): void {
    if (!('geolocation' in navigator)) return this.problem.set('This device cannot give its position.');
    this.locating.set(true);
    this.problem.set('');
    navigator.geolocation.getCurrentPosition(
      (p) => {
        this.locating.set(false);
        this.at.set({ latitude: p.coords.latitude, longitude: p.coords.longitude, accuracyM: Math.round(p.coords.accuracy) });
        this.ask();
      },
      () => {
        this.locating.set(false);
        this.problem.set('Your position was not given. The action can be recorded without it.');
      },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  /** What applies at the recorded place: the zone and, for a vendor, whether it is theirs. */
  private ask(): void {
    const at = this.at();
    if (!at) return;
    this.trl.get<TrlVendHere>('/vending/here', { lat: at.latitude, lng: at.longitude, vendor: this.vendor.trim() }).subscribe({
      next: (h) => {
        this.here.set(h);
        if (h.zone?.inside && !this.zoneId) this.zoneId = h.zone.id;
        if (h.fineCode && !this.fineCode) this.fineCode = h.fineCode;
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  send(): void {
    this.problem.set('');
    if (!this.vendor.trim() && !this.vendorName.trim()) return this.problem.set('Give the certificate or survey number, or the vendor\'s name.');
    if (this.place.trim().length < 3) return this.problem.set('Say where it happened.');
    if (this.kind === 'FINE' && !this.fineCode) return this.problem.set('Choose the reason for the fine.');
    if (this.kind !== 'FINE' && this.reason.trim().length < 3) return this.problem.set('Say why.');
    const items = this.items.split('\n').map((x) => x.trim()).filter(Boolean);
    if (this.kind === 'SEIZURE' && !items.length) return this.problem.set('List the goods seized.');
    this.busy.set(true);
    this.trl.post<{ action: TrlVendAction; message: string }>('/vending/actions', {
      kind: this.kind, vendor: this.vendor.trim() || null, vendorName: this.vendorName.trim() || null, zoneId: this.zoneId || null, place: this.place.trim(),
      fineCode: this.kind === 'FINE' ? this.fineCode : null, reason: this.reason.trim() || null, items, perishable: this.perishable, note: this.note.trim() || null,
      ...(this.at() ?? {}),
    }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.done.set(r);
        this.saved.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
