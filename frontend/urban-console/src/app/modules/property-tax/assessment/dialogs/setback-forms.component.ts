import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PropertySummary } from '../../../../core/models/ptx.model';
import { PlanningReferral, Surrender } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';
import { todayIso } from '../../ptx-utils';
import { feet } from '../floor-words';

/** Sends a building that stands too near the road or boundary to Town Planning. */
@Component({
  selector: 'app-referral-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Send to Town Planning" saveText="Send it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Property" hint="One with a measured setback below the approved one" [error]="err('rf-upin')"><app-ptx-find fieldId="rf-upin" only="BUILT" [(value)]="property" /></pj-field>
      <pj-field label="What was found" [error]="err('rf-note')"><textarea id="rf-note" class="pj-input" rows="4" maxlength="2000" name="note" [(ngModel)]="note"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class ReferralFormComponent extends PtxForm<PlanningReferral> implements OnInit {
  readonly upin = input('');
  property = '';
  note = '';

  ngOnInit(): void {
    this.property = this.upin();
  }

  save(): void {
    if (!this.fine([[!this.property, 'rf-upin', 'Choose the property'], [this.note.trim().length < 5, 'rf-note', 'Say what was found']])) return;
    this.send(this.ptx.post<PlanningReferral>(`/properties/${encodeURIComponent(this.property)}/planning-referral`, { note: this.note.trim() }), 'rf-upin');
  }
}

/** Records Town Planning's answer from its letter. */
@Component({
  selector: 'app-referral-answer',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    @let r = row();
    <app-ptx-dialog heading="Town Planning’s answer" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ r.upin }}: {{ feet(r.measuredFt) }} left open, {{ feet(r.approvedFt) }} approved.</p>
      <fieldset class="pj-choices"><legend>Answer</legend>
        <label class="pj-choice"><input type="radio" name="answer" value="REGULARISED" [(ngModel)]="f.answer" /><span>Regularised<span class="ptx-cell-note">The smaller setback is now approved. Any penalty ends from this half-year.</span></span></label>
        <label class="pj-choice"><input type="radio" name="answer" value="NO_DEVIATION" [(ngModel)]="f.answer" /><span>There is no deviation<span class="ptx-cell-note">Their measurement replaces ours. Any penalty ends from this half-year.</span></span></label>
        <label class="pj-choice"><input type="radio" name="answer" value="TO_BE_REMOVED" [(ngModel)]="f.answer" /><span>The deviation must be removed<span class="ptx-cell-note">The penalty goes on until it is</span></span></label>
      </fieldset>
      <div class="ptx-form-grid">
        <pj-field label="Letter number" [error]="err('ra-ref')"><input id="ra-ref" class="pj-input" name="ref" maxlength="80" [(ngModel)]="f.referenceNo" autocomplete="off" /></pj-field>
        @if (f.answer === 'NO_DEVIATION') { <pj-field label="Setback they measured (ft)" [error]="err('ra-ft')"><input id="ra-ft" class="pj-input short" type="number" min="0" step="0.1" inputmode="decimal" name="ft" [(ngModel)]="f.measuredSetbackFt" /></pj-field> }
      </div>
      <pj-field label="What the letter says" [error]="err('ra-note')"><textarea id="ra-note" class="pj-input" rows="3" maxlength="2000" name="note" [(ngModel)]="f.note"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class ReferralAnswerComponent extends PtxForm<PlanningReferral> {
  readonly row = input.required<PlanningReferral>();
  readonly feet = feet;
  f = { answer: 'REGULARISED', referenceNo: '', note: '', measuredSetbackFt: null as number | null };

  save(): void {
    const f = this.f;
    const none = f.answer === 'NO_DEVIATION';
    if (!this.fine([[f.referenceNo.trim().length < 2, 'ra-ref', 'Enter the letter number'], [none && !(Number(f.measuredSetbackFt) >= this.row().approvedFt), 'ra-ft', `Enter at least the approved ${feet(this.row().approvedFt)}`],
      [f.note.trim().length < 5, 'ra-note', 'Say what the letter says']])) return;
    this.send(this.ptx.post<PlanningReferral>(`/planning-referrals/${encodeURIComponent(this.row().referralNo)}/answer`, {
      answer: f.answer, referenceNo: f.referenceNo.trim(), note: f.note.trim(), measuredSetbackFt: none ? Number(f.measuredSetbackFt) : null }), 'ra-note');
  }
}

/** Records land an owner gave up for a road, which makes the site smaller from this half-year. */
@Component({
  selector: 'app-surrender-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Land given for a road" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Property" [error]="err('su-upin')"><app-ptx-find fieldId="su-upin" [(value)]="f.upin" (picked)="property.set($event)" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Road" [error]="err('su-road')"><input id="su-road" class="pj-input" name="road" maxlength="150" [(ngModel)]="f.roadName" autocomplete="off" /></pj-field>
        <pj-field label="Land given (sq yd)" [error]="err('su-area')"><input id="su-area" class="pj-input short" type="number" min="0" step="0.01" inputmode="decimal" name="area" [(ngModel)]="f.areaSqyd" /></pj-field>
        <pj-field label="Given on" [error]="err('su-on')"><input id="su-on" class="pj-input" type="date" name="on" [(ngModel)]="f.surrenderedOn" /></pj-field>
      </div>
      <fieldset class="pj-choices"><legend>What the owner got for it</legend>
        @for (c of ways; track c.value) { <label class="pj-choice"><input type="radio" name="way" [value]="c.value" [(ngModel)]="f.compensation" /><span>{{ c.label }}</span></label> }
      </fieldset>
      <div class="ptx-form-grid">
        @if (f.compensation === 'TDR' || f.compensation === 'CASH') { <pj-field [label]="f.compensation === 'TDR' ? 'TDR certificate number' : 'Award number'" [error]="err('su-ref')"><input id="su-ref" class="pj-input" name="ref" maxlength="80" [(ngModel)]="f.referenceNo" autocomplete="off" /></pj-field> }
        @if (f.compensation === 'SETBACK_RELAXATION') { <pj-field label="Setback now allowed (ft)" [error]="err('su-ft')"><input id="su-ft" class="pj-input short" type="number" min="0" step="0.1" inputmode="decimal" name="ft" [(ngModel)]="f.relaxedSetbackFt" /></pj-field> }
      </div>
      <pj-field label="Papers" hint="One on each line, for example the gift deed number" [error]="err('su-docs')"><textarea id="su-docs" class="pj-input" rows="2" name="docs" [(ngModel)]="papers"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class SurrenderFormComponent extends PtxForm<Surrender> {
  readonly property = signal<PropertySummary | null>(null);
  readonly ways = [{ value: 'TDR', label: 'A TDR certificate (extra building rights)' }, { value: 'CASH', label: 'Money' }, { value: 'SETBACK_RELAXATION', label: 'A smaller setback' }, { value: 'NONE', label: 'Nothing' }];
  papers = '';
  f = { upin: '', roadName: '', areaSqyd: null as number | null, surrenderedOn: todayIso(), compensation: 'TDR', referenceNo: '', relaxedSetbackFt: null as number | null };

  save(): void {
    const f = this.f;
    const docs = this.papers.split('\n').map((x) => x.trim()).filter(Boolean).slice(0, 10);
    const paid = f.compensation === 'TDR' || f.compensation === 'CASH';
    const relaxed = f.compensation === 'SETBACK_RELAXATION';
    if (!this.fine([
      [!f.upin, 'su-upin', 'Choose the property'], [f.roadName.trim().length < 2, 'su-road', 'Enter the road'], [!(Number(f.areaSqyd) > 0), 'su-area', 'Enter the area given'], [!f.surrenderedOn || f.surrenderedOn > todayIso(), 'su-on', 'Choose a date that is not in the future'],
      [paid && !f.referenceNo.trim(), 'su-ref', 'Enter the number'], [relaxed && !(Number(f.relaxedSetbackFt) >= 0 && f.relaxedSetbackFt !== null), 'su-ft', 'Enter the smaller setback'], [!docs.length, 'su-docs', 'Name at least one paper'],
    ])) return;
    this.send(this.ptx.post<Surrender>('/surrenders', { ...f, areaSqyd: Number(f.areaSqyd), roadName: f.roadName.trim(), referenceNo: paid ? f.referenceNo.trim() : null, relaxedSetbackFt: relaxed ? Number(f.relaxedSetbackFt) : null, documents: docs }), 'su-area');
  }
}
