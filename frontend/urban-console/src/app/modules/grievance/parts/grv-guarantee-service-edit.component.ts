import { Component, OnChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvGuaranteeService } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** The law's terms for one kind of complaint (GRV-FR-015): days allowed, the penalty for each day late, and the most it can reach. */
@Component({
  selector: 'app-grv-guarantee-service-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.isActive" /><span>Covered by the law</span></label>
      <pj-field label="Days allowed" [hint]="'The city’s own limit is ' + service().slaHours + ' hours'"><input class="pj-input short" type="number" min="1" [(ngModel)]="f.days" /></pj-field>
      <pj-field label="Penalty for each day late, in rupees"><input class="pj-input short" type="number" min="0" step="0.01" [(ngModel)]="f.penaltyPerDay" /></pj-field>
      <pj-field label="Most the penalty can reach, in rupees"><input class="pj-input short" type="number" min="0" step="0.01" [(ngModel)]="f.penaltyMax" /></pj-field>
      <p class="ptx-muted">A change applies to complaints that pass the limit from now on.</p>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save</button></div>
    </div>
  `,
})
export class GrvGuaranteeServiceEditComponent implements OnChanges {
  readonly service = input.required<GrvGuaranteeService>();
  readonly saved = output<GrvGuaranteeService>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly error = signal('');
  f: { isActive: boolean; days: number | null; penaltyPerDay: number | null; penaltyMax: number | null } = { isActive: true, days: null, penaltyPerDay: null, penaltyMax: null };

  ngOnChanges(): void {
    const s = this.service();
    // a kind not covered yet is opened to be covered
    this.f = { isActive: s.covered || s.days === null, days: s.days, penaltyPerDay: s.penaltyPerDay, penaltyMax: s.penaltyMax };
    this.error.set('');
  }

  save(): void {
    const f = this.f;
    if (!(Number(f.days) >= 1) || f.penaltyPerDay === null || f.penaltyMax === null) {
      this.error.set('Fill in the days and both amounts.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.grv.put<GrvGuaranteeService>(`/guarantee/services/${this.service().categoryCode}`, {
      days: Number(f.days), penaltyPerDay: Number(f.penaltyPerDay), penaltyMax: Number(f.penaltyMax), isActive: f.isActive,
    }).subscribe({
      next: (s) => { this.busy.set(false); this.saved.emit(s); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
