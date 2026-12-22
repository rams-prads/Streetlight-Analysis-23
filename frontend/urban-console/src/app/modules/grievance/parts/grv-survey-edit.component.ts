import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvSurvey, GrvWard } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { papersFromText, papersToText } from '../knowledge-utils';
import { QUESTION_TYPES } from '../survey-utils';

interface QuestionDraft { type: string; en: string; te: string; options: string }

/** Writing a ward survey (SRS GRV-FR-027). It can be changed until it is opened. */
@Component({
  selector: 'app-grv-survey-edit',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <pj-field label="Title"><input class="pj-input" maxlength="200" [(ngModel)]="f.titleEn" /></pj-field>
      <pj-field label="Title in Telugu" [optional]="true"><input class="pj-input" lang="te" maxlength="300" [(ngModel)]="f.titleTe" /></pj-field>
      <pj-field label="Why you are asking" [optional]="true"><textarea class="pj-input" rows="2" maxlength="500" [(ngModel)]="f.introEn"></textarea></pj-field>
      <pj-field label="Why you are asking, in Telugu" [optional]="true"><textarea class="pj-input" lang="te" rows="2" maxlength="700" [(ngModel)]="f.introTe"></textarea></pj-field>
      @for (q of f.questions; track q; let i = $index) {
        <div class="grv-q-edit" role="group" [attr.aria-label]="'Question ' + (i + 1)">
          <pj-field [label]="'Question ' + (i + 1)"><input class="pj-input" maxlength="250" [(ngModel)]="q.en" /></pj-field>
          <pj-field label="In Telugu" [optional]="true"><input class="pj-input" lang="te" maxlength="400" [(ngModel)]="q.te" /></pj-field>
          <pj-field label="How it is answered"><select class="pj-input" [(ngModel)]="q.type">@for (t of types; track t.code) { <option [value]="t.code">{{ t.text }}</option> }</select></pj-field>
          @if (q.type === 'CHOICE') { <pj-field label="Choices" hint="One on each line; add the Telugu after a | sign"><textarea class="pj-input" rows="3" [(ngModel)]="q.options"></textarea></pj-field> }
          @if (f.questions.length > 1) { <button type="button" class="pj-link" (click)="f.questions.splice(i, 1)">Remove this question</button> }
        </div>
      }
      @if (f.questions.length < 12) { <button type="button" class="pj-btn pj-btn-secondary" (click)="f.questions.push(blank('FACES'))">Add a question</button> }
      <pj-field label="First day"><input class="pj-input short" type="date" [(ngModel)]="f.opensOn" /></pj-field>
      <pj-field label="Last day"><input class="pj-input short" type="date" [(ngModel)]="f.closesOn" /></pj-field>
      <pj-field label="Answers wanted in each ward"><input class="pj-input short" type="number" min="1" max="10000" [(ngModel)]="f.targetPerWard" /></pj-field>
      <fieldset class="pj-choices">
        <legend>Where</legend>
        <label class="pj-choice"><input type="radio" name="sv-where" [value]="false" [(ngModel)]="some" /><span>Every ward</span></label>
        <label class="pj-choice"><input type="radio" name="sv-where" [value]="true" [(ngModel)]="some" /><span>Only some wards</span></label>
      </fieldset>
      @if (some) {
        <fieldset class="pj-choices grv-wards-pick">
          <legend>Wards</legend>
          @for (w of wards(); track w.wardId) { <label class="pj-choice"><input type="checkbox" [checked]="f.wardIds.includes(w.wardId)" (change)="pick(w.wardId)" /><span>{{ w.wardNumber }} · {{ w.wardName }}</span></label> }
        </fieldset>
      }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save as a draft</button>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancelled.emit()" [disabled]="busy()">Cancel</button>
      </div>
    </div>`,
})
export class GrvSurveyEditComponent implements OnInit {
  readonly survey = input<GrvSurvey | null>(null);
  readonly wards = input.required<GrvWard[]>();
  readonly saved = output<GrvSurvey>();
  readonly cancelled = output<void>();
  private grv = inject(GrvService);
  readonly types = QUESTION_TYPES;
  readonly busy = signal(false);
  readonly error = signal('');
  readonly blank = (type: string): QuestionDraft => ({ type, en: '', te: '', options: '' });
  some = false;
  f = { titleEn: '', titleTe: '', introEn: '', introTe: '', questions: [this.blank('FACES')], wardIds: [] as string[], targetPerWard: 30, opensOn: '', closesOn: '' };

  ngOnInit(): void {
    const s = this.survey();
    if (!s) return;
    this.f = {
      titleEn: s.titleEn, titleTe: s.titleTe || '', introEn: s.introEn || '', introTe: s.introTe || '', wardIds: [...s.wardIds], targetPerWard: s.targetPerWard, opensOn: s.opensOn, closesOn: s.closesOn,
      questions: s.questions.map((q) => ({ type: q.type, en: q.en, te: q.te || '', options: papersToText(q.options) })),
    };
    this.some = s.wardIds.length > 0;
  }

  pick(id: string): void {
    const w = this.f.wardIds;
    this.f.wardIds = w.includes(id) ? w.filter((x) => x !== id) : [...w, id];
  }

  save(): void {
    const f = this.f;
    const t = (v: string) => v.trim() || null;
    const missing = f.titleEn.trim().length < 5 ? 'Write the title.' : f.questions.some((q) => q.en.trim().length < 5) ? 'Write every question.'
      : !f.questions.some((q) => q.type === 'FACES') ? 'Ask at least one question with the three faces: the ward’s score is made from them.'
      : f.questions.some((q) => q.type === 'CHOICE' && papersFromText(q.options).length < 2) ? 'Give at least two choices, one on each line.'
      : !f.opensOn || !f.closesOn ? 'Choose the first and last day.' : f.closesOn < f.opensOn ? 'The last day cannot be before the first.' : this.some && !f.wardIds.length ? 'Choose the wards.' : '';
    this.error.set(missing);
    if (missing) return;
    const body = {
      titleEn: f.titleEn.trim(), titleTe: t(f.titleTe), introEn: t(f.introEn), introTe: t(f.introTe), wardIds: this.some ? f.wardIds : [], targetPerWard: Number(f.targetPerWard) || 30, opensOn: f.opensOn, closesOn: f.closesOn,
      questions: f.questions.map((q) => ({ type: q.type, en: q.en.trim(), te: t(q.te), options: q.type === 'CHOICE' ? papersFromText(q.options) : [] })),
    };
    const s = this.survey();
    this.busy.set(true);
    (s ? this.grv.put<GrvSurvey>(`/surveys/${encodeURIComponent(s.surveyNo)}`, body) : this.grv.post<GrvSurvey>('/surveys', body)).subscribe({
      next: (x) => { this.busy.set(false); this.saved.emit(x); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
