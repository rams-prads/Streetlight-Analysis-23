import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess, GrvSurvey } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { unanswered } from '../survey-utils';
import { GrvFacesComponent } from './grv-faces.component';

/** Answering a survey (SRS GRV-FR-027): a citizen for themselves, or staff asking someone at the door or by phone. */
@Component({
  selector: 'app-grv-survey-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, GrvFacesComponent],
  template: `
    @let s = survey();
    <form class="grv-form" (submit)="$event.preventDefault(); send()">
      @if (s.introEn) { <p class="ptx-muted">{{ L(s.introEn, s.introTe || undefined) }}</p> }
      @if (staff()) {
        <fieldset class="pj-choices">
          <legend>How are you asking?</legend>
          <label class="pj-choice"><input type="radio" name="sv-how" value="DOORSTEP" [(ngModel)]="channel" /><span>In person</span></label>
          <label class="pj-choice"><input type="radio" name="sv-how" value="CALL" [(ngModel)]="channel" /><span>By phone</span></label>
        </fieldset>
        <pj-field label="Their mobile number" hint="Only used to stop a second answer; it is not kept" [error]="tried() && !mobileOk() ? 'Enter a 10-digit mobile number' : ''">
          <input class="pj-input short" name="mobile" type="tel" inputmode="numeric" maxlength="10" autocomplete="off" [(ngModel)]="mobile" />
        </pj-field>
      }
      <pj-field [label]="staff() ? 'Ward they live in' : L('The ward you live in', 'మీరు నివసించే వార్డు')" [error]="tried() && !ward ? L('Choose the ward', 'వార్డు ఎంచుకోండి') : ''">
        <select class="pj-input" name="ward" [(ngModel)]="ward">
          <option value="">{{ L('Choose', 'ఎంచుకోండి') }}</option>
          @for (w of wards(); track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }
        </select>
      </pj-field>
      @for (q of s.questions; track q.id) {
        <fieldset class="grv-question">
          <legend>{{ L(q.en, q.te || undefined) }}@if (q.type === 'TEXT') { <span class="ptx-muted"> {{ L('(if you like)', '(ఐచ్ఛికం)') }}</span> }</legend>
          @switch (q.type) {
            @case ('FACES') { <app-grv-faces [value]="answers[q.id] || ''" (valueChange)="answers[q.id] = $event" /> }
            @case ('CHOICE') {
              <div class="pj-choices">
                @for (o of q.options; track $index) { <label class="pj-choice"><input type="radio" [name]="'sv-' + q.id" [value]="$index" [(ngModel)]="answers[q.id]" /><span>{{ L(o.en, o.te || undefined) }}</span></label> }
              </div>
            }
            @default { <textarea class="pj-input" rows="2" maxlength="1000" [name]="'sv-' + q.id" [attr.aria-label]="L(q.en, q.te || undefined)" [(ngModel)]="answers[q.id]"></textarea> }
          }
          @if (tried() && missing().includes(q.id)) { <p class="grv-error">{{ L('Choose an answer', 'సమాధానం ఎంచుకోండి') }}</p> }
        </fieldset>
      }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ staff() ? 'Record the answers' : L('Send my answers', 'నా సమాధానాలు పంపండి') }}</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()">{{ L('Cancel', 'రద్దు') }}</button>
      </div>
    </form>`,
})
export class GrvSurveyFormComponent {
  readonly survey = input.required<GrvSurvey>();
  readonly access = input.required<GrvAccess>();
  readonly sent = output<void>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  private i18n = inject(GrvI18nService);
  readonly staff = computed(() => !this.access().isCitizen);
  readonly L = (en: string, te?: string) => (this.staff() ? en : this.i18n.L(en, te));
  readonly wards = computed(() => this.access().wards.filter((w) => !this.survey().wardIds.length || this.survey().wardIds.includes(w.wardId)));
  readonly busy = signal(false);
  readonly tried = signal(false);
  readonly error = signal('');
  channel = 'DOORSTEP';
  mobile = '';
  ward = '';
  answers: Record<string, any> = {};

  mobileOk(): boolean {
    return /^[6-9]\d{9}$/.test(this.mobile.trim());
  }

  missing(): string[] {
    return unanswered(this.survey(), this.answers);
  }

  send(): void {
    this.tried.set(true);
    this.error.set('');
    if (!this.ward || (this.staff() && !this.mobileOk()) || this.missing().length) {
      this.error.set(this.L('Something is missing above.', 'పైన ఏదో పూరించలేదు.'));
      return;
    }
    this.busy.set(true);
    const body = { wardId: this.ward, answers: this.answers, ...(this.staff() ? { channel: this.channel, mobile: this.mobile.trim() } : {}) };
    this.grv.post(`/surveys/${encodeURIComponent(this.survey().surveyNo)}/answers`, body).subscribe({
      next: () => {
        this.busy.set(false);
        // staff go door to door in one ward: keep the ward for the next person
        this.answers = {};
        this.mobile = '';
        this.tried.set(false);
        this.sent.emit();
      },
      error: (e) => { this.busy.set(false); this.error.set(grvErrorText(e)); },
    });
  }
}
