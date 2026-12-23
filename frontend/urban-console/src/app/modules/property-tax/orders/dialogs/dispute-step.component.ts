import { Component, OnInit, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Floor, PropertyDetail, PtxAccess } from '../../../../core/models/ptx.model';
import { Dispute, DisputeOutcome } from '../../../../core/models/ptx-more.model';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFloorsEditorComponent } from '../../shared/ptx-floors-editor.component';
import { todayIso } from '../../ptx-utils';
import { DISPUTE_OUTCOMES } from '../order-words';

export type DisputeStep = 'HEARING' | 'STAY' | 'STAY_LIFTED' | 'ORDER' | 'HOLD' | 'CLOSE';

export const DISPUTE_STEP: Record<DisputeStep, { heading: string; save: string; button: string }> = {
  HEARING: { heading: 'Next hearing', save: 'Save the date', button: 'Next hearing' },
  STAY: { heading: 'Record a stay', save: 'Stop recovery', button: 'Record a stay' },
  STAY_LIFTED: { heading: 'The stay is lifted', save: 'Let recovery go on', button: 'Lift the stay' },
  ORDER: { heading: 'Record an interim order', save: 'Save the order', button: 'Interim order' },
  HOLD: { heading: 'Change the amount in dispute', save: 'Save the amount', button: 'Change the amount' },
  CLOSE: { heading: 'Close the case', save: 'Close the case', button: 'Close the case' },
};

/** One thing that happens in a dispute, or its end. An order that corrects the building's details works the tax out again. */
@Component({
  selector: 'app-dispute-step',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFloorsEditorComponent],
  template: `
    @let d = dispute();
    <app-ptx-dialog [heading]="words().heading" [saveText]="words().save" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ d.kindName }} {{ d.externalNo || d.refNo }}, {{ d.authority }}. {{ d.upin }}</p>
      @switch (step()) {
        @case ('HEARING') { <pj-field label="Hearing date" [error]="err('ds-on')"><input id="ds-on" class="pj-input" type="date" name="on" [(ngModel)]="f.on" /></pj-field> }
        @case ('STAY') {
          <pj-field label="Order number" [error]="err('ds-order')"><input id="ds-order" class="pj-input" name="order" maxlength="80" [(ngModel)]="f.orderNo" autocomplete="off" /></pj-field>
          <div class="ptx-form-grid">
            <pj-field label="From"><input id="ds-on" class="pj-input" type="date" name="on" [(ngModel)]="f.on" /></pj-field>
            <pj-field label="Until" hint="Leave empty if it runs until further orders" [optional]="true"><input class="pj-input" type="date" name="until" [min]="f.on" [(ngModel)]="f.until" /></pj-field>
          </div>
          <p class="ptx-muted">While the stay runs, no reminder, notice or recovery step goes out for this property.</p>
        }
        @case ('STAY_LIFTED') { <pj-field label="From"><input id="ds-on" class="pj-input" type="date" name="on" [(ngModel)]="f.on" /></pj-field> }
        @case ('ORDER') { <pj-field label="Order number" [error]="err('ds-order')"><input id="ds-order" class="pj-input" name="order" maxlength="80" [(ngModel)]="f.orderNo" autocomplete="off" /></pj-field> }
        @case ('HOLD') {
          <pj-field label="Amount in dispute (₹)" [hint]="'Now ' + money(d.heldAmount) + ', of ' + money(d.totalDue) + ' owed'" [error]="err('ds-amount')"><input id="ds-amount" class="pj-input short" type="number" min="0" step="0.01" inputmode="decimal" name="amount" [(ngModel)]="f.amount" /></pj-field>
        }
        @case ('CLOSE') {
          <fieldset class="pj-choices"><legend>How it ended</legend>
            @for (o of outcomes; track o.value) { <label class="pj-choice"><input type="radio" name="outcome" [value]="o.value" [(ngModel)]="f.outcome" /><span>{{ o.label }}</span></label> }
          </fieldset>
          @if (f.outcome !== 'WITHDRAWN') { <pj-field label="Order or settlement number" [error]="err('ds-order')"><input id="ds-order" class="pj-input" name="order" maxlength="80" [(ngModel)]="f.orderNo" autocomplete="off" /></pj-field> }
          @if (changes()) {
            <label class="pj-choice"><input type="checkbox" name="correct" [(ngModel)]="f.correct" (ngModelChange)="open()" /><span>The order changes the building’s details<span class="ptx-cell-note">The tax is worked out again and bills already raised are revised</span></span></label>
            @if (f.correct) {
              @if (!d.effectiveFrom) { <pj-field label="Corrected from" [error]="err('ds-on')"><input id="ds-on" class="pj-input" type="date" name="from" [(ngModel)]="f.on" /></pj-field> }
              @if (property(); as p) {
                <pj-field label="Plot area (sq yd)"><input class="pj-input short" type="number" min="0" step="0.1" inputmode="decimal" name="site" [(ngModel)]="f.site" /></pj-field>
                @if (p.propertyType === 'BUILT') { <app-ptx-floors-editor [floors]="floors" [access]="access()" (floorsChange)="floors = $event"></app-ptx-floors-editor> }
              } @else { <p class="ptx-muted">Loading the building’s details…</p> }
            }
          }
        }
      }
      <pj-field [label]="step() === 'HEARING' ? 'What it is for' : 'Note'" [error]="err('ds-text')"><textarea id="ds-text" class="pj-input" rows="3" maxlength="2000" name="note" [(ngModel)]="f.note"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class DisputeStepComponent extends PtxForm<Dispute> implements OnInit {
  readonly access = input.required<PtxAccess>();
  readonly dispute = input.required<Dispute>();
  readonly step = input.required<DisputeStep>();
  readonly words = computed(() => DISPUTE_STEP[this.step()]);
  readonly outcomes = DISPUTE_OUTCOMES;
  readonly money = moneyExact;
  readonly property = signal<PropertyDetail | null>(null);
  floors: Floor[] = [];
  f = { on: '', until: '', orderNo: '', amount: null as number | null, note: '', outcome: 'REJECTED' as DisputeOutcome, correct: false, site: 0 };

  ngOnInit(): void {
    if (this.step() === 'STAY' || this.step() === 'STAY_LIFTED') this.f.on = todayIso();
    if (this.step() === 'HOLD') this.f.amount = this.dispute().heldAmount;
  }

  /** Only an order in the owner's favour, or a settlement, can change the assessment. */
  changes(): boolean {
    return ['ALLOWED', 'PARTLY_ALLOWED', 'SETTLED'].includes(this.f.outcome);
  }

  open(): void {
    if (!this.f.correct || this.property()) return;
    this.ptx.property(this.dispute().upin!).subscribe({
      next: (p) => {
        this.f.site = p.siteAreaSqyd;
        this.floors = p.floors.map((x) => ({ ...x }));
        this.property.set(p);
      },
      error: () => this.errors.set([{ fieldId: 'ds-text', text: 'The building’s details could not be loaded. Close this and try again.' }]),
    });
  }

  save(): void {
    const f = this.f;
    const s = this.step();
    const no = encodeURIComponent(this.dispute().disputeNo);
    const correct = s === 'CLOSE' && this.changes() && f.correct;
    if (!this.fine([
      [(s === 'HEARING' || (correct && !this.dispute().effectiveFrom)) && !f.on, 'ds-on', 'Choose the date'],
      [(s === 'STAY' || s === 'ORDER' || (s === 'CLOSE' && f.outcome !== 'WITHDRAWN')) && !f.orderNo.trim(), 'ds-order', 'Enter the order number'],
      [s === 'HOLD' && !(f.amount !== null && f.amount >= 0), 'ds-amount', 'Enter an amount, or 0'],
      [f.note.trim().length < (s === 'CLOSE' ? 5 : 3), 'ds-text', 'Add a short note'], [correct && !this.property(), 'ds-text', 'Wait for the building’s details to load'],
    ])) return;
    if (s !== 'CLOSE') {
      this.send(this.ptx.post<Dispute>(`/disputes/${no}/events`, { kind: s, note: f.note.trim(), on: f.on || null, until: f.until || null, orderNo: f.orderNo.trim() || null, amount: s === 'HOLD' ? f.amount : null }),
        s === 'HOLD' ? 'ds-amount' : s === 'STAY' || s === 'ORDER' ? 'ds-order' : 'ds-text');
      return;
    }
    const p = this.property();
    this.send(this.ptx.post<Dispute>(`/disputes/${no}/close`, {
      outcome: f.outcome, orderNo: f.orderNo.trim() || null, note: f.note.trim(), effectiveFrom: correct ? f.on || null : null,
      property: correct && p ? { propertyType: p.propertyType, siteAreaSqyd: Number(f.site) } : null,
      floors: correct && p?.propertyType === 'BUILT' ? this.floors : null,
    }), 'ds-text');
  }
}
