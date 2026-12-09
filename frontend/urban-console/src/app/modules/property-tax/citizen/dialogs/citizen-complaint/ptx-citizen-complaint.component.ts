import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxAccess } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../../shared/ui';
import { errorText } from '../../../ptx-utils';

/** Raise a complaint about a property: what it is about and a few words (PT-52), then the complaint number. */
@Component({
  selector: 'app-ptx-citizen-complaint',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, ErrorSummaryComponent, FieldComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    @if (filed(); as c) {
      <pj-confirmation [heading]="L('Complaint received', 'ఫిర్యాదు అందింది')" [refLabel]="L('Your complaint number', 'మీ ఫిర్యాదు సంఖ్య')" [reference]="c.complaintNo">
        <p>{{ c.statusText }}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="done.emit()">{{ L('See your requests', 'మీ అభ్యర్థనలు చూడండి') }}</button></div>
      </pj-confirmation>
    } @else {
      <form class="pj-citizen-card" (submit)="$event.preventDefault(); send()" novalidate>
        <pj-error-summary [errors]="errors()" />
        <pj-field [label]="L('What is it about?', 'దేని గురించి?')" [hint]="hint()" [error]="err('complaint-category')">
          <select id="complaint-category" class="pj-input" name="category" [(ngModel)]="category">
            <option value="">{{ L('Choose…', 'ఎంచుకోండి…') }}</option>
            @for (c of access().codes['COMPLAINT_CATEGORY'] || []; track c.code) { <option [value]="c.code">{{ i18n.name(c) }}</option> }
          </select>
        </pj-field>
        <pj-field [label]="L('What is the problem?', 'సమస్య ఏమిటి?')" [error]="err('complaint-text')">
          <textarea id="complaint-text" class="pj-input" rows="3" name="description" [(ngModel)]="description"></textarea>
        </pj-field>
        <div class="pj-btn-row">
          <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Send the complaint', 'ఫిర్యాదు పంపండి') }}</button>
        </div>
      </form>
    }
  `,
})
export class PtxCitizenComplaintComponent {
  readonly access = input.required<PtxAccess>();
  readonly upin = input.required<string>();
  readonly mobile = input.required<string>();
  /** A complaint was registered: the account is out of date. */
  readonly sent = output<void>();
  readonly done = output<void>();
  private ptx = inject(PtxService);
  readonly i18n = inject(PtxI18nService);
  category = '';
  description = '';
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly filed = signal<any>(null);

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  hint(): string {
    const c = this.access().codes['COMPLAINT_CATEGORY']?.find((x) => x.code === this.category);
    return (c?.extra as any)?.['hint'] || '';
  }

  send(): void {
    const list: PjFormError[] = [];
    if (!this.category) list.push({ fieldId: 'complaint-category', text: this.L('Choose what it is about', 'దేని గురించో ఎంచుకోండి') });
    if (this.description.trim().length < 10) list.push({ fieldId: 'complaint-text', text: this.L('Describe the problem in at least 10 characters', 'కనీసం 10 అక్షరాల్లో సమస్య వివరించండి') });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    this.ptx.post<any>('/complaints', { upin: this.upin(), category: this.category, description: this.description.trim(), mobileNumber: this.mobile(), channel: 'PORTAL' }).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.filed.set(c);
        this.sent.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'complaint-text', text: `The complaint was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
