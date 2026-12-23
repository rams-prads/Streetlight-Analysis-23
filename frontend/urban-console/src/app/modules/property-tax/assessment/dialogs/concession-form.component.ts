import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Concession } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';
import { todayIso } from '../../ptx-utils';

/** Gives a concession, or a tax relief that comes from a government scheme, with its paper and its last date. */
@Component({
  selector: 'app-concession-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Give a concession" saveText="Give it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Property" [error]="err('cn-upin')"><app-ptx-find fieldId="cn-upin" [(value)]="f.upin" /></pj-field>
      <fieldset class="pj-choices"><legend>Where it comes from</legend>
        <label class="pj-choice"><input type="radio" name="kind" value="CONCESSION" [(ngModel)]="f.kind" /><span>An order of the corporation or the state</span></label>
        <label class="pj-choice"><input type="radio" name="kind" value="SCHEME" [(ngModel)]="f.kind" /><span>A government scheme</span></label>
      </fieldset>
      <div class="ptx-form-grid">
        <pj-field label="Name" hint="For example, war widow or solar rooftop" [error]="err('cn-name')"><input id="cn-name" class="pj-input" name="name" maxlength="160" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
        <pj-field label="Percent off the tax" [error]="err('cn-percent')"><input id="cn-percent" class="pj-input short" type="number" min="1" max="100" step="0.5" inputmode="decimal" name="percent" [(ngModel)]="f.percent" /></pj-field>
      </div>
      @if (f.kind === 'SCHEME') { <pj-field label="Scheme application number" [error]="err('cn-scheme')"><input id="cn-scheme" class="pj-input" name="scheme" maxlength="80" [(ngModel)]="f.schemeRef" autocomplete="off" /></pj-field> }
      <pj-field label="Order or certificate" hint="The number of the paper that allows it" [error]="err('cn-doc')"><input id="cn-doc" class="pj-input" name="doc" maxlength="200" [(ngModel)]="f.documentRef" autocomplete="off" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="From" [error]="err('cn-from')"><input id="cn-from" class="pj-input" type="date" name="from" [(ngModel)]="f.validFrom" /></pj-field>
        <pj-field label="Until" hint="Leave empty if it has no last date" [optional]="true" [error]="err('cn-to')"><input id="cn-to" class="pj-input" type="date" name="to" [min]="f.validFrom" [(ngModel)]="f.validTo" /></pj-field>
      </div>
      <pj-field label="Note" [optional]="true"><textarea class="pj-input" rows="2" name="note" [(ngModel)]="f.note"></textarea></pj-field>
      <p class="ptx-muted">The tax is worked out again from this half-year. You are reminded before the concession ends, and it stops by itself on its last date.</p>
    </app-ptx-dialog>
  `,
})
export class ConcessionFormComponent extends PtxForm<Concession> implements OnInit {
  readonly upin = input('');
  f = { upin: '', kind: 'CONCESSION', name: '', percent: null as number | null, schemeRef: '', documentRef: '', validFrom: todayIso(), validTo: '', note: '' };

  ngOnInit(): void {
    this.f.upin = this.upin();
  }

  save(): void {
    const f = this.f;
    const pct = Number(f.percent);
    if (!this.fine([
      [!f.upin, 'cn-upin', 'Choose the property'], [f.name.trim().length < 3, 'cn-name', 'Enter its name'], [!(pct > 0 && pct <= 100), 'cn-percent', 'Enter a percent from 1 to 100'],
      [f.kind === 'SCHEME' && !f.schemeRef.trim(), 'cn-scheme', 'Enter the scheme application number'], [f.documentRef.trim().length < 3, 'cn-doc', 'Enter the order or certificate number'],
      [!f.validFrom, 'cn-from', 'Choose the first date'], [!!f.validTo && f.validTo < f.validFrom, 'cn-to', 'The last date must be after the first'],
    ])) return;
    this.send(this.ptx.post<Concession>('/concessions', {
      ...f, percent: pct, name: f.name.trim(), documentRef: f.documentRef.trim(), validTo: f.validTo || null, note: f.note.trim() || null, schemeRef: f.kind === 'SCHEME' ? f.schemeRef.trim() : null,
    }), 'cn-upin');
  }
}

/** Carries a concession on with a new paper and a later last date. */
@Component({
  selector: 'app-concession-renew',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    <app-ptx-dialog [heading]="'Renew ' + row().name" saveText="Renew it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ row().upin }}, {{ row().percent }}% off the tax. {{ row().stateText }}</p>
      <pj-field label="New order or certificate" [error]="err('cr-doc')"><input id="cr-doc" class="pj-input" name="doc" maxlength="200" [(ngModel)]="documentRef" autocomplete="off" /></pj-field>
      <pj-field label="Until" [error]="err('cr-to')"><input id="cr-to" class="pj-input" type="date" name="to" [(ngModel)]="validTo" /></pj-field>
    </app-ptx-dialog>
  `,
})
export class ConcessionRenewComponent extends PtxForm<Concession> {
  readonly row = input.required<Concession>();
  documentRef = '';
  validTo = '';

  save(): void {
    if (!this.fine([[this.documentRef.trim().length < 3, 'cr-doc', 'Enter the new order or certificate number'],
      [!this.validTo || this.validTo <= (this.row().validTo || todayIso()), 'cr-to', 'Choose a date later than the one it has now']])) return;
    this.send(this.ptx.post<Concession>(`/concessions/${encodeURIComponent(this.row().concessionNo)}/renew`, { validTo: this.validTo, documentRef: this.documentRef.trim() }), 'cr-to');
  }
}
