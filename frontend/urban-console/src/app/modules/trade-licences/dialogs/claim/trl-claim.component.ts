import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlService } from '../../../../core/services/trl.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** Lists a licence the trader already holds under their sign-in: the licence number and the mobile number on it. */
@Component({
  selector: 'app-trl-claim',
  standalone: true,
  imports: [FormsModule, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Add a licence you hold" (closed)="closed.emit()">
      <form class="pj-form-stack" id="trl-claim-form" (submit)="$event.preventDefault(); save()" novalidate>
        <p>For a licence issued before you had a sign-in, or at the counter.</p>
        @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Licence number" hint="As printed on the licence"><input class="pj-input short" name="no" maxlength="30" autocomplete="off" [(ngModel)]="form.licenceNo" /></pj-field>
        <pj-field label="Mobile number" hint="The one given for the licence"><input class="pj-input short" name="mobile" inputmode="numeric" maxlength="10" autocomplete="tel-national" [(ngModel)]="form.mobile" /></pj-field>
      </form>
      <div pjPanelFoot class="trl-foot">
        <button type="submit" form="trl-claim-form" class="pj-btn pj-btn-main" [disabled]="busy()">Add the licence</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlClaimComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<string>();
  private trl = inject(TrlService);
  readonly busy = signal(false);
  readonly problem = signal('');
  form = { licenceNo: '', mobile: '' };

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = { licenceNo: '', mobile: '' };
      });
    });
  }

  save(): void {
    const mobile = this.form.mobile.replace(/\D/g, '');
    if (this.form.licenceNo.trim().length < 3 || !/^[6-9]\d{9}$/.test(mobile)) {
      this.problem.set('Give the licence number and a 10-digit mobile number.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string }>('/portal/licences/claim', { licenceNo: this.form.licenceNo.trim(), mobile }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(r.message);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
