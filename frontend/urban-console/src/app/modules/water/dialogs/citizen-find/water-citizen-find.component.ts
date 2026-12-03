import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';

/** Finds a connection that is not on the citizen's own properties: the consumer number and its registered mobile (SRS 3.1.1). */
@Component({
  selector: 'app-water-citizen-find',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <form class="pj-citizen-card" (submit)="$event.preventDefault(); send()" novalidate>
      <h2 class="pj-heading">{{ heading() }}</h2>
      <pj-error-summary [errors]="errors()" />
      <pj-field [label]="i18n.t('consumerNo')" [hint]="L('It is printed on your water bill', 'ఇది మీ నీటి బిల్లుపై ఉంటుంది')" [error]="err('find-no')">
        <input id="find-no" class="pj-input" name="consumerNo" autocomplete="off" [(ngModel)]="consumerNo" />
      </pj-field>
      <pj-field [label]="i18n.t('mobile')" [hint]="L('The mobile registered with the connection', 'కనెక్షన్‌తో నమోదైన మొబైల్')" [error]="err('find-mobile')">
        <input id="find-mobile" class="pj-input" name="mobile" type="tel" inputmode="numeric" maxlength="10" autocomplete="tel" [(ngModel)]="mobile" />
      </pj-field>
      <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-secondary">{{ L('Find the connection', 'కనెక్షన్ కనుగొనండి') }}</button></div>
    </form>
  `,
})
export class WaterCitizenFindComponent {
  readonly heading = input.required<string>();
  readonly find = output<{ consumerNo: string; mobile: string }>();
  readonly i18n = inject(WaterI18nService);
  consumerNo = '';
  mobile = '';
  readonly errors = signal<PjFormError[]>([]);

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  send(): void {
    const list: PjFormError[] = [];
    if (!this.consumerNo.trim()) list.push({ fieldId: 'find-no', text: this.L('Enter the consumer number', 'వినియోగదారు సంఖ్య నమోదు చేయండి') });
    if (!/^\d{10}$/.test(this.mobile.trim())) list.push({ fieldId: 'find-mobile', text: this.L('Enter the 10-digit mobile number', '10 అంకెల మొబైల్ సంఖ్య నమోదు చేయండి') });
    this.errors.set(list);
    if (!list.length) this.find.emit({ consumerNo: this.consumerNo.trim().toUpperCase(), mobile: this.mobile.trim() });
  }
}
