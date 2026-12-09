import { Component, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { errorText } from '../../water-utils';

/** Send meter reading (WB-18): the number on the meter and a photo of it, on one page. */
@Component({
  selector: 'app-water-citizen-reading',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, ErrorSummaryComponent, FieldComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    @if (sent(); as s) {
      <pj-confirmation [heading]="L('Reading received', 'రీడింగ్ అందింది')">
        <p>{{ s }}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="sent.set('')">{{ L('Send another reading', 'మరో రీడింగ్ పంపండి') }}</button></div>
      </pj-confirmation>
    } @else {
      <form class="pj-citizen-card" (submit)="$event.preventDefault(); send()" novalidate>
        <p class="pj-muted">{{ L('Read the number on your meter and send it with a clear photo. An officer checks any unusual reading before it is billed.', 'మీ మీటర్‌పై సంఖ్యను చదివి స్పష్టమైన ఫోటోతో పంపండి. అసాధారణ రీడింగ్‌ను బిల్లుకు ముందు అధికారి పరిశీలిస్తారు.') }}</p>
        <pj-error-summary [errors]="errors()" />
        <pj-field [label]="L('Reading shown on the meter', 'మీటర్‌పై చూపిన రీడింగ్')" [error]="err('reading-value')">
          <input id="reading-value" class="pj-input short" name="value" type="number" min="0" inputmode="decimal" [(ngModel)]="value" />
        </pj-field>
        <pj-field [label]="i18n.t('takePhoto')" [hint]="photoRef ? L('Photo attached', 'ఫోటో జతచేయబడింది') : ''" [error]="err('reading-photo')">
          <input id="reading-photo" class="pj-input" type="file" accept="image/*" capture="environment" (change)="photo($event)" [disabled]="uploading()" />
        </pj-field>
        <div class="pj-btn-row">
          <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">{{ L('Send the reading', 'రీడింగ్ పంపండి') }}</button>
        </div>
      </form>
    }
  `,
})
export class WaterCitizenReadingComponent {
  readonly consumerNo = input.required<string>();
  readonly mobile = input.required<string>();
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  value: number | null = null;
  photoRef = '';
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly sent = signal('');

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  photo(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.uploading.set(false);
        this.photoRef = r.ref;
        this.errors.update((l) => l.filter((e) => e.fieldId !== 'reading-photo'));
      },
      error: (e) => {
        this.uploading.set(false);
        this.errors.set([{ fieldId: 'reading-photo', text: `The photo was not uploaded: ${errorText(e)}` }]);
      },
    });
  }

  send(): void {
    const list: PjFormError[] = [];
    const missing = this.value === null || (this.value as unknown) === '' || Number(this.value) < 0;
    if (missing) list.push({ fieldId: 'reading-value', text: this.L('Enter the number on the meter', 'మీటర్‌పై సంఖ్య నమోదు చేయండి') });
    if (!this.photoRef) list.push({ fieldId: 'reading-photo', text: this.L('Add a photo of the meter', 'మీటర్ ఫోటో జతచేయండి') });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    this.water.post<any>('/citizen/self-reading', { consumerNo: this.consumerNo(), mobileNumber: this.mobile(), readingValue: Number(this.value),
      photoRef: this.photoRef, latitude: null, longitude: null }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.value = null;
        this.photoRef = '';
        this.sent.set(r.status === 'PENDING_REVIEW'
          ? this.L('It is unusual, so an officer will check it before billing.', 'ఇది అసాధారణంగా ఉంది, బిల్లుకు ముందు అధికారి పరిశీలిస్తారు.')
          : this.L('It will be used for your next bill.', 'ఇది మీ తదుపరి బిల్లుకు ఉపయోగించబడుతుంది.'));
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'reading-value', text: `The reading was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
