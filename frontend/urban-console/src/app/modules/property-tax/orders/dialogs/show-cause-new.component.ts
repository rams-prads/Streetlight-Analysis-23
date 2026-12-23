import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ShowCause, ShowCausePurpose } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';

/** Prepares a show-cause notice. The reasons and the amount come from the record it belongs to; the officer checks them before sending. */
@Component({
  selector: 'app-show-cause-new',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Prepare a show-cause notice" saveText="Prepare the notice" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <fieldset class="pj-choices"><legend>What the owner must answer</legend>
        @for (p of purposes; track p.value) {
          <label class="pj-choice"><input type="radio" name="purpose" [value]="p.value" [(ngModel)]="purpose" /><span>{{ p.label }}<span class="ptx-cell-note">{{ p.hint }}</span></span></label>
        }
      </fieldset>
      @switch (purpose) {
        @case ('RECOVERY') {
          <pj-field label="Recovery case number" [error]="err('sc-ref')"><input id="sc-ref" class="pj-input" name="ref" [(ngModel)]="ref" autocomplete="off" /></pj-field>
        }
        @case ('SETBACK_PENALTY') {
          <pj-field label="Property" [error]="err('sc-ref')"><app-ptx-find fieldId="sc-ref" [(value)]="upin" /></pj-field>
        }
        @default {
          <pj-field label="Application number" [error]="err('sc-ref')"><input id="sc-ref" class="pj-input" name="ref" [(ngModel)]="ref" autocomplete="off" /></pj-field>
        }
      }
      <p class="ptx-muted">Nothing is sent yet. You check the reasons first, then send it. A different officer decides it.</p>
    </app-ptx-dialog>
  `,
})
export class ShowCauseNewComponent extends PtxForm<ShowCause> implements OnInit {
  /** What it is about, when it is started from a recovery case, an application or a property. */
  readonly start = input<{ purpose: ShowCausePurpose; ref: string } | null>(null);
  readonly purposes: { value: ShowCausePurpose; label: string; hint: string }[] = [
    { value: 'RECOVERY', label: 'Before recovery action', hint: 'Before a warrant, an attachment or sealing for unpaid tax' },
    { value: 'BACK_ASSESSMENT', label: 'Tax for earlier years', hint: 'Before the tax is corrected for periods already billed' },
    { value: 'UNDER_DECLARATION', label: 'Under-declared self-assessment', hint: 'The owner’s own figures were well below what was measured' },
    { value: 'SETBACK_PENALTY', label: 'Setback shortfall', hint: 'The building is nearer to the road or boundary than approved' },
  ];
  purpose: ShowCausePurpose = 'RECOVERY';
  ref = '';
  upin = '';

  ngOnInit(): void {
    const s = this.start();
    if (!s) return;
    this.purpose = s.purpose;
    if (s.purpose === 'SETBACK_PENALTY') this.upin = s.ref;
    else this.ref = s.ref;
  }

  save(): void {
    const byProperty = this.purpose === 'SETBACK_PENALTY';
    const ref = byProperty ? this.upin : this.ref.trim();
    if (!this.fine([[!ref, 'sc-ref', byProperty ? 'Choose the property' : this.purpose === 'RECOVERY' ? 'Enter the recovery case number' : 'Enter the application number']])) return;
    this.send(this.ptx.post<ShowCause>('/show-causes', { purpose: this.purpose, [byProperty ? 'upin' : this.purpose === 'RECOVERY' ? 'caseNo' : 'applicationNo']: ref }), 'sc-ref');
  }
}
