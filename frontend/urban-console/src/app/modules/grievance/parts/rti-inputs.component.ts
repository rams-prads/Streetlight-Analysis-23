import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiApplicationDetail, RtiDocument, RtiInput, RtiInputDepartment } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcome } from '../../property-tax/shared/ptx-register';
import { dayText, grvErrorText } from '../grv-utils';
import { rtiInputTag, todayInIndia } from '../rti-utils';

/**
 * What the PIO asked other departments for (Section 5(4), SRS GRV-FR-022), inside the application: each question with its answer
 * and documents, and asking another department. The applicant never sees this part.
 */
@Component({
  selector: 'app-rti-inputs',
  standalone: true,
  imports: [FormsModule, IconComponent, FieldComponent, TagComponent],
  template: `
    @if (list().length || app().can.askDepartment) {
      <section class="ptx-home-panel wtr-section" aria-labelledby="rti-inputs">
        <h3 id="rti-inputs" class="wtr-block-title">Information from departments</h3>
        @if (!list().length && !asking()) { <p class="ptx-muted">Held by another department? Ask its officer. They see the question, not who applied.</p> }
        @for (i of list(); track i.id) {
          <div class="rti-appeal">
            <div class="rti-appeal-head"><b>{{ i18n.L(i.departmentEn, i.departmentTe) }}</b><pj-tag [tone]="tag(i).tone">{{ tag(i).text }}</pj-tag></div>
            <dl class="wtr-kv">
              <div class="grv-kv-wide"><dt>Asked for</dt><dd>{{ i.question }}</dd></div>
              <div><dt>Asked</dt><dd>{{ dayText(i.askedAt) }}<span class="ptx-cell-note">{{ i.askedToName }}</span></dd></div>
              <div><dt>{{ i.answeredAt ? 'Answered' : 'Answer due by' }}</dt><dd [class.grv-late]="i.late">{{ dayText(i.answeredAt || i.dueAt) }}@if (i.answeredByName) { <span class="ptx-cell-note">{{ i.answeredByName }}</span> }</dd></div>
              @if (i.answer) { <div class="grv-kv-wide"><dt>Their answer</dt><dd>{{ i.answer }}</dd></div> }
            </dl>
            @if (i.documents.length) {
              <ul class="rti-docs">
                @for (d of i.documents; track d.ref) { <li><button type="button" class="pj-btn pj-btn-secondary" (click)="download.emit(d)"><app-icon name="ri-download-2-line" [size]="18"></app-icon> {{ d.name }}</button></li> }
              </ul>
            }
          </div>
        }
        @if (app().can.askDepartment) {
          @if (asking()) {
            <div class="wtr-inline-form">
              <div class="wtr-form-grid">
                <pj-field label="Department" [error]="err('department')">
                  <select class="pj-input" [(ngModel)]="f.departmentCode">
                    <option value="">Choose the department</option>
                    @for (d of departments(); track d.code) { <option [value]="d.code">{{ i18n.name(d) }} ({{ d.officerName }})</option> }
                  </select>
                </pj-field>
                <pj-field label="Answer by" [optional]="true" [hint]="'Left empty: ' + (time()['departmentDays'] ?? 7) + ' days, or sooner if the reply is due soon'">
                  <input class="pj-input short" type="date" [min]="today" [(ngModel)]="f.dueOn" />
                </pj-field>
              </div>
              <pj-field label="What you need from them" hint="Do not name the applicant" [error]="err('question')"><textarea class="pj-input" rows="3" maxlength="2000" [(ngModel)]="f.question"></textarea></pj-field>
              <div class="pj-btn-row">
                <button type="button" class="pj-btn pj-btn-main" (click)="send()" [disabled]="busy()" [attr.aria-busy]="busy()">Ask the department</button>
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(false)" [disabled]="busy()">Cancel</button>
              </div>
            </div>
          } @else {
            <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="start()">
              <app-icon name="ri-questionnaire-line" [size]="18"></app-icon> {{ list().length ? 'Ask another department' : 'Ask a department' }}</button></div>
          }
        }
      </section>
    }`,
})
export class RtiInputsComponent {
  readonly app = input.required<RtiApplicationDetail>();
  readonly time = input<{ [key: string]: number }>({});
  readonly saved = output<{ app: RtiApplicationDetail; notice: PtxOutcome }>();
  readonly failed = output<PtxOutcome>();
  readonly download = output<RtiDocument>();

  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly dayText = dayText;
  readonly tag = rtiInputTag;
  readonly today = todayInIndia();
  readonly list = computed<RtiInput[]>(() => this.app().inputs ?? []);
  readonly departments = signal<RtiInputDepartment[]>([]);
  readonly asking = signal(false);
  readonly busy = signal(false);
  private tried = signal(false);
  f = { departmentCode: '', question: '', dueOn: '' };

  start(): void {
    this.f = { departmentCode: '', question: '', dueOn: '' };
    this.tried.set(false);
    this.asking.set(true);
    if (!this.departments().length) {
      this.grv.get<RtiInputDepartment[]>('/rti/input-departments').subscribe({
        next: (d) => this.departments.set(d),
        error: (e) => this.failed.emit({ tone: 'error', text: `The departments could not be loaded: ${grvErrorText(e)}` }),
      });
    }
  }

  problem(): { field: string; text: string } | null {
    if (!this.f.departmentCode) return { field: 'department', text: 'Choose the department that holds it.' };
    return this.f.question.trim().length < 10 ? { field: 'question', text: 'Say what you need (10 letters or more).' } : null;
  }

  err(field: string): string {
    const p = this.tried() ? this.problem() : null;
    return p?.field === field ? p.text : '';
  }

  send(): void {
    this.tried.set(true);
    if (this.problem()) return;
    this.busy.set(true);
    const body = { departmentCode: this.f.departmentCode, question: this.f.question.trim(), dueOn: this.f.dueOn || null };
    this.grv.post<RtiApplicationDetail>(`/rti/applications/${encodeURIComponent(this.app().rtiNo)}/inputs`, body).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.asking.set(false);
        const last = d.inputs?.at(-1);
        this.saved.emit({ app: d, notice: { tone: 'ok', text: `Asked ${last?.askedToName || 'the department'}, to answer by ${dayText(last?.dueAt)}.` } });
      },
      error: (e) => {
        this.busy.set(false);
        this.failed.emit({ tone: 'error', text: `Nothing was sent: ${grvErrorText(e)}` });
      },
    });
  }
}
