import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlService } from '../../../../core/services/trl.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** Lists under the trader's sign-in a licence they already hold, or an application made on the state's single window. */
@Component({
  selector: 'app-trl-claim',
  standalone: true,
  imports: [FormsModule, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Add one you hold" (closed)="closed.emit()">
      <form class="pj-form-stack" id="trl-claim-form" (submit)="$event.preventDefault(); save()" novalidate>
        <div class="trl-choices">
          <button type="button" class="trl-choice-card" [attr.aria-pressed]="what() === 'licence'" (click)="what.set('licence')"><b>A licence</b><small>Issued before you had a sign-in, or at the counter</small></button>
          <button type="button" class="trl-choice-card" [attr.aria-pressed]="what() === 'application'" (click)="what.set('application')"><b>An application</b><small>Made on the state's single window</small></button>
        </div>
        @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        <pj-field [label]="what() === 'licence' ? 'Licence number' : 'Application number'" [hint]="what() === 'licence' ? 'As printed on the licence' : 'Sent to you by the city, such as AP-2026-00012'"><input class="pj-input short" name="no" maxlength="30" autocomplete="off" [(ngModel)]="form.licenceNo" /></pj-field>
        <pj-field label="Mobile number" [hint]="what() === 'licence' ? 'The one given for the licence' : 'The one given on the single window'"><input class="pj-input short" name="mobile" inputmode="numeric" maxlength="10" autocomplete="tel-national" [(ngModel)]="form.mobile" /></pj-field>
      </form>
      <div pjPanelFoot class="trl-foot">
        <button type="submit" form="trl-claim-form" class="pj-btn pj-btn-main" [disabled]="busy()">{{ what() === 'licence' ? 'Add the licence' : 'Add the application' }}</button>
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
  readonly what = signal<'licence' | 'application'>('licence');
  form = { licenceNo: '', mobile: '' };

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.what.set('licence');
        this.form = { licenceNo: '', mobile: '' };
      });
    });
  }

  save(): void {
    const mobile = this.form.mobile.replace(/\D/g, '');
    if (this.form.licenceNo.trim().length < 3 || !/^[6-9]\d{9}$/.test(mobile)) {
      this.problem.set(`Give the ${this.what()} number and a 10-digit mobile number.`);
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    const no = this.form.licenceNo.trim();
    const licence = this.what() === 'licence';
    this.trl.post<{ message: string }>(licence ? '/portal/licences/claim' : '/portal/applications/claim', licence ? { licenceNo: no, mobile } : { applicationNo: no, mobile }).subscribe({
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
