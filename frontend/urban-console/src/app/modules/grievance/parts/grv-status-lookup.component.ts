import { Component, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvThing } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent, PjSummaryRow, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { thingMoney, thingTag } from '../status-utils';

/**
 * One "where does it stand" question (SRS GRV-FR-025): a number in, the live answer out. At the desk the answer also says whose
 * it is, so the person asking can be checked; a citizen looking up something not under their sign-in gives its registered mobile.
 */
@Component({
  selector: 'app-grv-status-lookup',
  standalone: true,
  imports: [FormsModule, FieldComponent, SummaryListComponent, TagComponent],
  template: `
    <form class="grv-form" (submit)="ask($event)">
      <pj-field [label]="L('Number', 'సంఖ్య')" [hint]="L('On the bill, receipt, licence or message: a property, consumer, licence, application, complaint or RTI number', 'బిల్లు, రసీదు, లైసెన్సు లేదా సందేశంలో ఉన్న సంఖ్య')">
        <input class="pj-input" name="number" maxlength="60" autocomplete="off" autocapitalize="characters" [(ngModel)]="number" />
      </pj-field>
      @if (staff()) {
        <fieldset class="pj-choices"><legend>They are asking</legend>
          <label class="pj-choice"><input type="radio" name="channel" value="WALK_IN" [(ngModel)]="channel" /><span>At the counter</span></label>
          <label class="pj-choice"><input type="radio" name="channel" value="CALL_CENTRE" [(ngModel)]="channel" /><span>By phone</span></label>
        </fieldset>
      } @else {
        <pj-field [label]="L('Mobile number registered with it', 'దానికి నమోదైన మొబైల్ నంబర్')" [hint]="L('Not needed when it is your own', 'మీ స్వంతమైతే అవసరం లేదు')" [optional]="true">
          <input class="pj-input short" name="mobile" type="tel" inputmode="numeric" maxlength="10" autocomplete="tel-national" [(ngModel)]="mobile" />
        </pj-field>
      }
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Find it', 'వెతకండి') }}</button></div>
    </form>
    <div aria-live="polite">
      @if (found(); as x) {
        <section class="grv-answer">
          <h3>{{ x.title }} <pj-tag [tone]="tag().tone">{{ tag().text }}</pj-tag></h3>
          <p class="grv-answer-text">{{ x.text }}</p>
          <pj-summary-list [rows]="rows()" />
        </section>
      }
    </div>`,
})
export class GrvStatusLookupComponent {
  readonly staff = input(false);
  private grv = inject(GrvService);
  private i18n = inject(GrvI18nService);
  /** Staff screens are in English. */
  readonly L = (en: string, te?: string) => (this.staff() ? en : this.i18n.L(en, te));
  readonly busy = signal(false);
  readonly error = signal('');
  readonly found = signal<GrvThing | null>(null);
  number = '';
  mobile = '';
  channel = 'WALK_IN';

  readonly tag = computed(() => thingTag(this.found()!, this.L));
  readonly rows = computed<PjSummaryRow[]>(() => {
    const x = this.found()!;
    return [
      { label: this.L('Number', 'సంఖ్య'), value: x.number, mono: true },
      ...(x.amountDue ? [{ label: this.L('To pay', 'చెల్లించాలి'), value: thingMoney(x, this.L) }] : []),
      ...(x.place ? [{ label: this.L('Place', 'స్థలం'), value: x.place }] : []),
      ...(this.staff() ? [{ label: 'In the name of', value: x.holder || '' }, { label: 'Registered mobile', value: x.mobileMasked || 'None' }] : []),
    ];
  });

  ask(e?: Event): void {
    e?.preventDefault();
    if (this.busy()) return;
    this.found.set(null);
    const number = this.number.trim();
    const mobile = this.mobile.trim();
    const wrong = number.length < 3 ? this.L('Enter the number to look up.', 'వెతకాల్సిన సంఖ్య నమోదు చేయండి.')
      : mobile && !/^[6-9]\d{9}$/.test(mobile) ? this.L('Enter a 10-digit mobile number that starts with 6, 7, 8 or 9.', '6, 7, 8 లేదా 9తో మొదలయ్యే 10 అంకెల మొబైల్ నంబర్ నమోదు చేయండి.') : '';
    this.error.set(wrong);
    if (wrong) return;
    this.busy.set(true);
    this.grv.post<GrvThing>('/status/find', this.staff() ? { number, channel: this.channel } : { number, mobile: mobile || null }).subscribe({
      next: (x) => { this.found.set(x); this.busy.set(false); },
      error: (err) => { this.error.set(grvErrorText(err)); this.busy.set(false); },
    });
  }
}
