import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvPetitionTicket } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { GrvPetitionFieldsComponent, noPetition } from './grv-petition-fields.component';
import { GrvScanFileComponent } from './grv-scan-file.component';

export type PetitionStep = 'schedule' | 'hear' | 'ask' | 'report' | 'review';

export const STEP_TEXT: { [k in PetitionStep]: string } = {
  schedule: 'Give a turn', hear: 'Record the hearing', ask: 'Ask for a report', report: 'Write the report', review: 'Review the report',
};

/** One step on a petition (SRS GRV-FR-003): a turn at a grievance day, what was said there, the report, or its review. */
@Component({
  selector: 'app-grv-petition-work',
  standalone: true,
  imports: [FormsModule, FieldComponent, GrvPetitionFieldsComponent, GrvScanFileComponent],
  template: `
    <div class="grv-form">
      @switch (step()) {
        @case ('schedule') { <app-grv-petition-fields [(value)]="day" [only]="true" /> }
        @case ('hear') {
          <fieldset class="pj-choices"><legend>Did they come?</legend>
            <label class="pj-choice"><input type="radio" name="grv-heard" value="HEARD" [(ngModel)]="result" /><span>Yes, they were heard</span></label>
            <label class="pj-choice"><input type="radio" name="grv-heard" value="ABSENT" [(ngModel)]="result" /><span>No. They can be given another day</span></label>
          </fieldset>
        }
        @case ('review') {
          <fieldset class="pj-choices"><legend>Your decision</legend>
            <label class="pj-choice"><input type="radio" name="grv-review" value="ACCEPTED" [(ngModel)]="result" /><span>Accept it. The petitioner is told</span></label>
            <label class="pj-choice"><input type="radio" name="grv-review" value="RETURNED" [(ngModel)]="result" /><span>Send it back</span></label>
          </fieldset>
        }
      }
      @if (step() === 'ask' || (step() === 'hear' && result === 'HEARD')) {
        <pj-field label="What is to be done"><textarea class="pj-input" rows="4" maxlength="2000" [(ngModel)]="text"></textarea></pj-field>
        @if (step() === 'hear') { <label class="pj-choice"><input type="checkbox" [(ngModel)]="wanted" /><span>Ask the department for an action-taken report</span></label> }
        @if (wanted || step() === 'ask') { <pj-field label="Report due by" [optional]="true" [hint]="'Left empty: ' + reportDays() + ' days from today'"><input class="pj-input" type="date" [min]="today" [(ngModel)]="due" /></pj-field> }
      }
      @if (step() === 'report') {
        @if (t().petition.direction) { <p class="pj-citizen-note"><b>Asked:</b> {{ t().petition.direction }}</p> }
        <pj-field label="What was done" hint="A senior officer reads it and accepts it or sends it back"><textarea class="pj-input" rows="6" maxlength="5000" [(ngModel)]="text"></textarea></pj-field>
        <app-grv-scan-file label="A document or photo" [(ref)]="file" (working)="uploading.set($event)" />
      }
      @if (step() === 'review' && result === 'RETURNED') { <pj-field label="What is missing"><textarea class="pj-input" rows="3" maxlength="1000" [(ngModel)]="text"></textarea></pj-field> }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">{{ step() === 'report' ? 'Send the report' : 'Save' }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>`,
})
export class GrvPetitionWorkComponent {
  readonly t = input.required<GrvPetitionTicket>();
  readonly step = input.required<PetitionStep>();
  readonly reportDays = input(7);
  readonly saved = output<GrvPetitionTicket>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly error = signal('');
  readonly today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  day = noPetition();
  result = '';
  text = '';
  wanted = true;
  due = '';
  file = '';

  /** What is missing, or ''. */
  problem(): string {
    const short = (n: number, what: string) => (this.text.trim().length < n ? what : '');
    switch (this.step()) {
      case 'schedule': return this.day.dayId ? '' : 'Choose a day.';
      case 'hear': return !this.result ? 'Say whether they came.' : this.result === 'HEARD' ? short(5, 'Write what is to be done (5 letters or more).') : '';
      case 'ask': return short(5, 'Write what the report should cover (5 letters or more).');
      case 'report': return short(10, 'Write what was done (10 letters or more).');
      case 'review': return !this.result ? 'Accept it or send it back.' : this.result === 'RETURNED' ? short(5, 'Say what is missing (5 letters or more).') : '';
    }
  }

  save(): void {
    this.error.set(this.problem());
    if (this.error()) return;
    const text = this.text.trim() || null;
    const [path, body] = ({
      schedule: ['schedule', { dayId: this.day.dayId }],
      hear: ['hearing', { result: this.result, direction: this.result === 'HEARD' ? text : null, reportWanted: this.wanted, reportDue: (this.wanted && this.due) || null }],
      ask: ['ask-report', { direction: text, reportDue: this.due || null }],
      report: ['report', { report: text, fileRef: this.file || null }],
      review: ['review', { result: this.result, note: text }],
    } as { [k in PetitionStep]: [string, object] })[this.step()];
    this.busy.set(true);
    this.grv.post<GrvPetitionTicket>(`/petitions/${this.t().petition.petitionNo}/${path}`, body).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
