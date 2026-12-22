import { Component, OnChanges, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvGuaranteeLaw } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';

/** The law itself: its name, from when complaints count, and whether it is in force (GRV-FR-015). */
@Component({
  selector: 'app-grv-guarantee-law',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <section class="ptx-home-panel wtr-section" aria-labelledby="grv-law">
      <h2 id="grv-law" class="wtr-block-title">The law</h2>
      <p class="ptx-muted">Its limits run beside the city’s own time limits, and are not moved by extra time, priority or a transfer.</p>
      <div class="wtr-form-grid">
        <pj-field label="Name of the law"><input class="pj-input" [(ngModel)]="f.law" [disabled]="!canManage()" autocomplete="off" /></pj-field>
        <pj-field label="Complaints count from"><input class="pj-input" type="date" [(ngModel)]="f.fromDate" [disabled]="!canManage()" /></pj-field>
      </div>
      <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.inForce" [disabled]="!canManage()" /><span>In force in this city</span></label>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      @if (canManage()) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save the law</button></div> }
    </section>
  `,
})
export class GrvGuaranteeLawComponent implements OnChanges {
  readonly law = input.required<GrvGuaranteeLaw>();
  readonly canManage = input(false);
  readonly saved = output<GrvGuaranteeLaw>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly error = signal('');
  f: GrvGuaranteeLaw = { inForce: false, law: '', fromDate: '' };

  ngOnChanges(): void {
    this.f = { ...this.law() };
  }

  save(): void {
    const value = { inForce: this.f.inForce, law: this.f.law.trim(), fromDate: this.f.fromDate || '' };
    this.busy.set(true);
    this.error.set('');
    this.grv.put('/settings/guarantee', { value }).subscribe({
      next: () => { this.busy.set(false); this.saved.emit(value); },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
