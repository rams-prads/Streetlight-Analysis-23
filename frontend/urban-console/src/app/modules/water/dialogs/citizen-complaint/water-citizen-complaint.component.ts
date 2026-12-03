import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { currentPosition, errorText } from '../../water-utils';

/** Report a problem (WB-50): what it is, in a few words, with a photo and the location when the citizen can give them. */
@Component({
  selector: 'app-water-citizen-complaint',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, ErrorSummaryComponent, FieldComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    @if (filed(); as no) {
      <pj-confirmation [heading]="L('Complaint received', 'ఫిర్యాదు అందింది')" [refLabel]="L('Your complaint number', 'మీ ఫిర్యాదు సంఖ్య')" [reference]="no">
        <p>{{ L('You get an SMS at each step.', 'ప్రతి దశలో SMS వస్తుంది.') }}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="filed.set('')">{{ L('Report another problem', 'మరో సమస్య తెలపండి') }}</button></div>
      </pj-confirmation>
    } @else {
      <form class="pj-citizen-card" (submit)="$event.preventDefault(); send()" novalidate>
        <h2 class="pj-heading">{{ L('Report a problem', 'సమస్య తెలపండి') }}</h2>
        <pj-error-summary [errors]="errors()" />
        <pj-field [label]="L('What is it?', 'ఏమిటి?')">
          <select class="pj-input" name="type" [(ngModel)]="type">@for (t of types; track t) { <option [value]="t">{{ i18n.t(t) }}</option> }</select>
        </pj-field>
        <pj-field [label]="L('Tell us what is wrong', 'సమస్య వివరించండి')" [error]="err('complaint-text')">
          <textarea id="complaint-text" class="pj-input" rows="3" name="description" [(ngModel)]="description"></textarea>
        </pj-field>
        <pj-field [label]="L('Photo', 'ఫోటో')" [optional]="true" [hint]="photoRef ? L('Photo attached', 'ఫోటో జతచేయబడింది') : ''" [error]="err('complaint-photo')">
          <input id="complaint-photo" class="pj-input" type="file" accept="image/*" capture="environment" (change)="photo($event)" [disabled]="uploading()" />
        </pj-field>
        <pj-field [label]="L('Location', 'స్థానం')" [optional]="true" [hint]="latitude !== null ? latitude + ', ' + longitude : ''" [error]="err('complaint-gps')">
          <button id="complaint-gps" type="button" class="pj-btn pj-btn-secondary" (click)="locate()">{{ L('Use my location', 'నా స్థానం ఉపయోగించండి') }}</button>
        </pj-field>
        <div class="pj-btn-row">
          <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy() || uploading()" [attr.aria-busy]="busy()">{{ L('Send the complaint', 'ఫిర్యాదు పంపండి') }}</button>
        </div>
      </form>
    }
  `,
})
export class WaterCitizenComplaintComponent {
  readonly consumerNo = input.required<string>();
  readonly mobile = input.required<string>();
  /** A complaint was registered: the list of complaints is out of date. */
  readonly sent = output<void>();
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  readonly types = ['NO_SUPPLY', 'LEAK', 'DIRTY_WATER', 'METER', 'BILLING', 'OTHER'];
  type = 'NO_SUPPLY';
  description = '';
  photoRef = '';
  latitude: number | null = null;
  longitude: number | null = null;
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly filed = signal('');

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
      },
      error: (e) => {
        this.uploading.set(false);
        this.errors.set([{ fieldId: 'complaint-photo', text: `The photo was not uploaded: ${errorText(e)}` }]);
      },
    });
  }

  async locate(): Promise<void> {
    try {
      const p = await currentPosition();
      this.latitude = p.lat;
      this.longitude = p.lng;
      this.errors.set([]);
    } catch (e: any) {
      this.errors.set([{ fieldId: 'complaint-gps', text: `The location could not be read: ${e?.message || 'the device did not give one'}` }]);
    }
  }

  send(): void {
    if (this.description.trim().length < 5) {
      this.errors.set([{ fieldId: 'complaint-text', text: this.L('Describe the problem in a few words', 'సమస్యను కొన్ని మాటల్లో వివరించండి') }]);
      return;
    }
    this.errors.set([]);
    this.busy.set(true);
    this.water.post<any>('/complaints', { complaintType: this.type, description: this.description.trim(), photoRef: this.photoRef || null,
      latitude: this.latitude, longitude: this.longitude, source: 'PORTAL', consumerNo: this.consumerNo(), complainantMobile: this.mobile() }).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.filed.set(c.complaintNo);
        this.description = '';
        this.photoRef = '';
        this.latitude = this.longitude = null;
        this.sent.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'complaint-text', text: `The complaint was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
