import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterComplaint } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { FieldComponent } from '../../../../shared/ui';
import { callName } from '../../call-utils';
import { errorText } from '../../water-utils';

/** A closed complaint asks the person who made it: is it fixed? "No" opens it again (SRS WTR-FR-029). */
@Component({
  selector: 'app-water-citizen-answer',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  host: { class: 'pj-citizen-card' },
  template: `
    <h3 class="pj-heading">{{ L('Is it fixed?', 'సమస్య తీరిందా?') }}</h3>
    <p>{{ title() }} · <span class="pj-mono">{{ complaint().complaintNo }}</span>@if (complaint().closingRemark) { <span class="ptx-cell-note">{{ L('What was done: ', 'చేసిన పని: ') }}{{ complaint().closingRemark }}</span> }</p>
    @if (no()) {
      <pj-field [label]="L('What is still wrong?', 'ఇంకా ఏమి సమస్య ఉంది?')" [error]="error()"><textarea class="pj-input" rows="2" maxlength="1000" [(ngModel)]="remark"></textarea></pj-field>
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="send(false)" [disabled]="busy()">{{ L('Open it again', 'మళ్లీ తెరవండి') }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="no.set(false); error.set('')" [disabled]="busy()">{{ L('Go back', 'వెనుకకు') }}</button>
      </div>
    } @else {
      @if (error()) { <p class="wtr-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="send(true)" [disabled]="busy()">{{ L('Yes, it is fixed', 'అవును, తీరింది') }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="no.set(true)" [disabled]="busy()">{{ L('No, it is not', 'లేదు, తీరలేదు') }}</button>
      </div>
    }
  `,
})
export class WaterCitizenAnswerComponent {
  readonly complaint = input.required<WaterComplaint>();
  /** Answered: true when the person says it is fixed. */
  readonly answered = output<boolean>();
  private water = inject(WaterService);
  private i18n = inject(WaterI18nService);
  readonly no = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  remark = '';

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  title(): string {
    return callName(this.complaint(), this.i18n.lang(), (k) => this.i18n.t(k));
  }

  send(fixed: boolean): void {
    const remark = this.remark.trim();
    if (!fixed && remark.length < 5) return this.error.set(this.L('Say what is still wrong, in a few words.', 'ఇంకా ఏమి సమస్య ఉందో కొన్ని మాటల్లో చెప్పండి.'));
    this.busy.set(true);
    this.error.set('');
    this.water.post(`/complaints/${encodeURIComponent(this.complaint().complaintNo)}/answer`, { fixed, remark: fixed ? null : remark }).subscribe({
      next: () => { this.busy.set(false); this.answered.emit(fixed); },
      error: (e) => { this.busy.set(false); this.error.set(`${this.L('Not saved', 'సేవ్ కాలేదు')}: ${errorText(e)}`); },
    });
  }
}
