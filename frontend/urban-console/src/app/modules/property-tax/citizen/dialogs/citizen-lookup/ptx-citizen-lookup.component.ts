import { Component, Input, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../../shared/ui';

/**
 * A number and the registered mobile: how a citizen proves a property (add it, or pay for another one) or follows an
 * application. One page, so it stays one form.
 */
@Component({
  selector: 'app-ptx-citizen-lookup',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <form class="pj-citizen-card" (submit)="$event.preventDefault(); check()" novalidate>
      <pj-error-summary [errors]="errors()" />
      <pj-field [label]="numberLabel()" [hint]="numberHint()" [error]="err('lookup-number')">
        <input id="lookup-number" class="pj-input" name="number" autocomplete="off" [(ngModel)]="number" />
      </pj-field>
      <pj-field [label]="i18n.t('citizenMobile')" [error]="err('lookup-mobile')">
        <input id="lookup-mobile" class="pj-input" name="mobile" type="tel" inputmode="numeric" maxlength="10" autocomplete="tel" [(ngModel)]="mobile" />
      </pj-field>
      <div class="pj-btn-row">
        <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ buttonLabel() }}</button>
      </div>
      @if (note()) { <p class="pj-muted">{{ note() }}</p> }
    </form>
  `,
})
export class PtxCitizenLookupComponent {
  readonly numberLabel = input.required<string>();
  readonly numberHint = input<string>('');
  readonly buttonLabel = input.required<string>();
  readonly note = input<string>('');
  readonly busy = input<boolean>(false);
  /** Filled in when the portal already knows it, e.g. following an application listed on the property. */
  @Input() number = '';
  @Input() mobile = '';
  readonly send = output<{ number: string; mobile: string }>();
  readonly i18n = inject(PtxI18nService);
  readonly errors = signal<PjFormError[]>([]);

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  check(): void {
    const list: PjFormError[] = [];
    if (this.number.trim().length < 3) list.push({ fieldId: 'lookup-number', text: this.L('Enter the number', 'సంఖ్య నమోదు చేయండి') });
    if (!/^\d{10}$/.test(this.mobile.trim())) list.push({ fieldId: 'lookup-mobile', text: this.L('Enter the 10-digit mobile number', '10 అంకెల మొబైల్ సంఖ్య నమోదు చేయండి') });
    this.errors.set(list);
    if (!list.length) this.send.emit({ number: this.number.trim(), mobile: this.mobile.trim() });
  }
}
