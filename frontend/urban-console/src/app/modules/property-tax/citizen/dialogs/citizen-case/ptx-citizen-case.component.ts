import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxCase } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { dateText } from '../../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError, TagComponent } from '../../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../../shared/ptx-register';
import { errorText } from '../../../ptx-utils';

/**
 * One application as its owner follows it: where it has got to, and, when the notice allows it, the objection or the
 * petition to revise the tax.
 */
@Component({
  selector: 'app-ptx-citizen-case',
  standalone: true,
  imports: [FormsModule, ErrorSummaryComponent, FieldComponent, TagComponent, PtxOutcomeComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (item(); as c) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ c.typeLabel }}</h2>
        <p class="pj-muted"><span class="pj-mono">{{ c.applicationNo }}</span></p>
        <p class="pj-citizen-note">{{ c.statusText }}</p>
        <ol class="pj-citizen-steps">
          @for (s of c.steps; track s.code) {
            <li><span>{{ s.label }}</span><pj-tag [tone]="s.status === 'DONE' ? 'done' : s.status === 'CURRENT' ? 'pending' : s.status === 'REJECTED' ? 'problem' : 'neutral'">{{ stepText(s.status) }}</pj-tag></li>
          }
        </ol>

        @if (c.currentStep === 'NOTICE' && c.objectionUntil && !c.objectionText) {
          <form (submit)="$event.preventDefault(); object(c.applicationNo)" novalidate class="pj-citizen-section">
            <h3 class="pj-heading">{{ i18n.t('citizenObject') }}</h3>
            <pj-error-summary [errors]="errors()" />
            <pj-field [label]="L('What is wrong?', 'ఏది తప్పు?')" [hint]="L('You can object until ', 'అభ్యంతర గడువు ') + date(c.objectionUntil)" [error]="err('object-text')">
              <textarea id="object-text" class="pj-input" rows="3" name="objection" [(ngModel)]="objection"></textarea>
            </pj-field>
            <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">{{ L('Send the objection', 'అభ్యంతరం పంపండి') }}</button></div>
          </form>
        }
        @if (c.objectionText) {
          <p>{{ L('Your objection', 'మీ అభ్యంతరం') }}: {{ c.objectionText }}. {{ c.objectionDecision || L('It is being looked into.', 'పరిశీలనలో ఉంది.') }}</p>
        }
        @for (p of c.petitions || []; track p.id) {
          <p><b>{{ p.levelName }}</b> <span class="pj-mono">{{ p.petitionNo }}</span> <pj-tag [tone]="p.status === 'FILED' ? 'pending' : p.status === 'REJECTED' ? 'problem' : 'done'">{{ words(p.status) }}</pj-tag>
            @if (p.decision) { <span class="pj-item-sub">{{ p.decision }}</span> }</p>
        }
        @if (c.petitionOptions?.message) { <p class="pj-muted">{{ c.petitionOptions?.message }}</p> }
        @if (c.petitionOptions?.canFile; as level) {
          <form (submit)="$event.preventDefault(); petition(c.applicationNo, level)" novalidate class="pj-citizen-section">
            <pj-error-summary [errors]="errors()" />
            <pj-field [label]="L('What is wrong with the tax?', 'పన్నులో ఏది తప్పు?')" [error]="err('petition-text')">
              <textarea id="petition-text" class="pj-input" rows="3" name="petition" [(ngModel)]="grounds"></textarea>
            </pj-field>
            <div class="pj-btn-row">
              <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">{{ level === 'APPEAL' ? L('File an appeal', 'అప్పీలు చేయండి') : L('Ask the Commissioner to revise', 'సవరణ కోసం కమిషనర్‌ను కోరండి') }}</button>
            </div>
          </form>
        }
      </section>
    }
  `,
})
export class PtxCitizenCaseComponent {
  readonly item = input.required<PtxCase | null>();
  readonly mobile = input.required<string>();
  /** Something was sent: the application is out of date. */
  readonly changed = output<void>();
  private ptx = inject(PtxService);
  readonly i18n = inject(PtxI18nService);
  readonly date = dateText;
  objection = '';
  grounds = '';
  readonly errors = signal<PjFormError[]>([]);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  stepText(status: string): string {
    if (status === 'SKIPPED') return this.L('Not needed', 'అవసరం లేదు');
    if (status === 'REJECTED') return this.L('Turned down', 'తిరస్కరించబడింది');
    return status === 'DONE' ? this.L('Done', 'పూర్తయింది') : status === 'CURRENT' ? this.L('Now', 'ఇప్పుడు') : this.L('Later', 'తర్వాత');
  }

  words(status: string): string {
    const t = (status || '').replace(/_/g, ' ').toLowerCase();
    return t.charAt(0).toUpperCase() + t.slice(1);
  }

  object(no: string): void {
    if (this.objection.trim().length < 10) {
      this.errors.set([{ fieldId: 'object-text', text: this.L('Write at least 10 characters', 'కనీసం 10 అక్షరాలు రాయండి') }]);
      return;
    }
    this.send(`/citizen/cases/${encodeURIComponent(no)}/objection`, { mobileNumber: this.mobile(), text: this.objection.trim() },
      () => this.L('Your objection was received. The Revenue Officer will decide it.', 'మీ అభ్యంతరం అందింది. రెవెన్యూ అధికారి నిర్ణయిస్తారు.'), 'object-text');
  }

  petition(no: string, level: string): void {
    if (this.grounds.trim().length < 20) {
      this.errors.set([{ fieldId: 'petition-text', text: this.L('Write at least 20 characters', 'కనీసం 20 అక్షరాలు రాయండి') }]);
      return;
    }
    this.send(`/citizen/cases/${encodeURIComponent(no)}/petition`, { level, grounds: this.grounds.trim(), mobileNumber: this.mobile() },
      (r) => `${r.message}. ${this.L('Keep the number', 'ఈ సంఖ్యను ఉంచుకోండి')} ${r.petitionNo}.`, 'petition-text');
  }

  private send(path: string, body: object, done: (r: any) => string, fieldId: string): void {
    this.errors.set([]);
    this.busy.set(true);
    this.ptx.post<any>(path, body).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.objection = this.grounds = '';
        this.notice.set({ tone: 'ok', text: done(r) });
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId, text: `It was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
