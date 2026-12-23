import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PropertySummary } from '../../../../core/models/ptx.model';
import { Dispute } from '../../../../core/models/ptx-more.model';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';

/** Records a court or tribunal case about a property's tax, and how much of the dues it holds back. */
@Component({
  selector: 'app-dispute-new',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Record a court case" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-muted">Objections, revision petitions and appeals come here by themselves. Use this for a case filed in a court or tribunal.</p>
      <pj-field label="Property" [error]="err('ds-upin')"><app-ptx-find fieldId="ds-upin" [(value)]="f.upin" (picked)="property.set($event)" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Court or tribunal" [error]="err('ds-court')"><input id="ds-court" class="pj-input" name="court" maxlength="160" [(ngModel)]="f.authority" autocomplete="off" /></pj-field>
        <pj-field label="Case number" [error]="err('ds-no')"><input id="ds-no" class="pj-input" name="no" maxlength="80" [(ngModel)]="f.externalNo" autocomplete="off" /></pj-field>
      </div>
      <pj-field label="What it is about" [error]="err('ds-text')"><textarea id="ds-text" class="pj-input" rows="3" maxlength="2000" name="subject" [(ngModel)]="f.subject"></textarea></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Amount in dispute (₹)" [hint]="property() ? 'Of the ' + owed() + ' owed. This part is held out of recovery.' : 'This part is held out of recovery'" [error]="err('ds-amount')"><input id="ds-amount" class="pj-input short" type="number" min="0" step="0.01" inputmode="decimal" name="amount" [(ngModel)]="f.heldAmount" /></pj-field>
        <pj-field label="Next hearing" [optional]="true"><input class="pj-input" type="date" name="hearing" [(ngModel)]="f.nextHearingOn" /></pj-field>
      </div>
      <pj-field label="Application the case is about" hint="Only if it challenges a decision made here" [optional]="true"><input class="pj-input" name="app" [(ngModel)]="f.applicationNo" autocomplete="off" /></pj-field>
    </app-ptx-dialog>
  `,
})
export class DisputeNewComponent extends PtxForm<Dispute> implements OnInit {
  readonly upin = input('');
  readonly property = signal<PropertySummary | null>(null);
  f = { upin: '', authority: '', externalNo: '', subject: '', heldAmount: 0, nextHearingOn: '', applicationNo: '' };

  ngOnInit(): void {
    this.f.upin = this.upin();
  }

  owed(): string {
    return moneyExact(this.property()?.totalDue);
  }

  save(): void {
    const f = this.f;
    if (!this.fine([
      [!f.upin, 'ds-upin', 'Choose the property'], [f.authority.trim().length < 3, 'ds-court', 'Enter the court or tribunal'], [f.externalNo.trim().length < 2, 'ds-no', 'Enter the case number'],
      [f.subject.trim().length < 10, 'ds-text', 'Say what the case is about (10 letters or more)'], [!(Number(f.heldAmount) >= 0), 'ds-amount', 'Enter an amount, or 0'],
    ])) return;
    this.send(this.ptx.post<Dispute>('/disputes', {
      upin: f.upin, authority: f.authority.trim(), externalNo: f.externalNo.trim(), subject: f.subject.trim(), heldAmount: Number(f.heldAmount),
      nextHearingOn: f.nextHearingOn || null, applicationNo: f.applicationNo.trim() || null,
    }), 'ds-amount');
  }
}
