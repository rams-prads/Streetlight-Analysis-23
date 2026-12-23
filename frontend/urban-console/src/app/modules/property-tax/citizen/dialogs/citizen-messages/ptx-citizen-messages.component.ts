import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CitizenAccount } from '../../../../../core/models/ptx.model';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { PtxService } from '../../../../../core/services/ptx.service';
import { ErrorSummaryComponent, PjFormError } from '../../../../../shared/ui';
import { errorText } from '../../../ptx-utils';

/** The language and the way a person wants to be told about bills, payments and applications. */
@Component({
  selector: 'app-ptx-citizen-messages',
  standalone: true,
  imports: [FormsModule, ErrorSummaryComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <form class="pj-citizen-card" (submit)="$event.preventDefault(); save()" novalidate>
      <pj-error-summary [errors]="errors()" />
      <fieldset class="pj-choices" id="msg-language" tabindex="-1"><legend>{{ L('Language of the messages', 'సందేశాల భాష') }}</legend>
        @for (l of languages(); track l.code) { <label class="pj-choice"><input type="radio" name="language" [value]="l.code" [(ngModel)]="language" /><span>{{ l.name }}</span></label> }
      </fieldset>
      <fieldset class="pj-choices"><legend>{{ L('Send them by', 'పంపే విధానం') }}</legend>
        @for (c of channels; track c.value) { <label class="pj-choice"><input type="radio" name="channel" [value]="c.value" [(ngModel)]="channel" /><span>{{ L(c.en, c.te) }}</span></label> }
      </fieldset>
      <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Save', 'సేవ్ చేయండి') }}</button></div>
    </form>
  `,
})
export class PtxCitizenMessagesComponent implements OnInit {
  readonly account = input.required<CitizenAccount>();
  readonly mobile = input.required<string>();
  /** What was saved, in words. */
  readonly saved = output<string>();
  private ptx = inject(PtxService);
  private i18n = inject(PtxI18nService);
  readonly languages = signal<{ code: string; name: string }[]>([]);
  readonly channels = [
    { value: 'SMS', en: 'SMS', te: 'SMS' }, { value: 'WHATSAPP', en: 'WhatsApp', te: 'వాట్సాప్' }, { value: null, en: 'Whatever the office uses', te: 'కార్యాలయం వాడే విధానం' },
  ];
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  language = '';
  channel: string | null = null;

  ngOnInit(): void {
    this.language = this.account().contactPreference?.language || this.i18n.lang().toUpperCase();
    this.channel = this.account().contactPreference?.channel ?? null;
    this.ptx.get<{ code: string; name: string }[]>('/languages').subscribe({ next: (l) => this.languages.set(l), error: (e) => this.errors.set([{ fieldId: 'msg-language', text: errorText(e) }]) });
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  save(): void {
    this.errors.set([]);
    this.busy.set(true);
    this.ptx.post<{ languageName: string }>('/contact-preference', { number: this.account().property.upin, mobile: this.mobile(), language: this.language, channel: this.channel }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(this.L(`Saved. Messages to this mobile will be in ${r.languageName}.`, `సేవ్ అయింది. ఈ మొబైల్‌కు సందేశాలు ${r.languageName}లో వస్తాయి.`));
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'msg-language', text: errorText(e) }]);
      },
    });
  }
}
