import { Component, Input, inject, output, signal, viewChild } from '@angular/core';
import { GrvAccess, RtiApplication } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { dayText } from '../grv-utils';
import { feeText, rupees } from '../rti-utils';
import { RtiApplyFormComponent } from '../parts/rti-apply-form.component';
import { RtiDrawerComponent } from '../parts/rti-drawer.component';

/**
 * Taking an RTI application (GRV-G20): at a counter, by post or e-mail for staff; online for a citizen. Ends on a confirmation
 * with the application number, the fee and when the reply is due (or, online, the fee to pay now).
 */
@Component({
  selector: 'app-rti-apply',
  standalone: true,
  imports: [...PJ_UI, RtiApplyFormComponent, RtiDrawerComponent],
  template: `
    <div [class.pj-citizen]="access.isCitizen">
      @if (filed(); as a) {
        <pj-confirmation [heading]="a.status === 'FEE_DUE' ? L('Your application is saved', 'మీ దరఖాస్తు నమోదైంది') : L('The application is registered', 'దరఖాస్తు నమోదైంది')"
          [refLabel]="L('RTI application number', 'RTI దరఖాస్తు సంఖ్య')" [reference]="a.rtiNo">
          <p>{{ L('It goes to', 'ఇది వెళ్ళేది:') }} <b>{{ i18n.L(a.unitEn || '', a.unitTe) }}</b>{{ a.pioName ? ' (' + a.pioName + ')' : '' }}.</p>
          @if (a.status === 'FEE_DUE') {
            <p>{{ L('Pay the fee of', 'రుసుము') }} <b>{{ rupees(a.feeAmount) }}</b> {{ L('to send it. The 30 days start when it is paid.', 'చెల్లించాక పంపబడుతుంది. 30 రోజులు అప్పటి నుండి.') }}</p>
          } @else {
            <p>{{ L('Fee', 'రుసుము') }}: {{ feeText(a) }}. {{ L('The reply is due by', 'సమాధాన గడువు') }} <b>{{ dayText(a.dueAt) }}</b>{{ a.lifeLiberty ? L(' (48 hours: life or liberty)', ' (48 గంటలు)') : '' }}.</p>
            <p>{{ L('The applicant is told by SMS at each step.', 'ప్రతి దశలో SMS ద్వారా తెలియజేస్తాం.') }}</p>
          }
          <div class="pj-btn-row">
            @if (a.status === 'FEE_DUE') {
              <button type="button" class="pj-btn pj-btn-main" (click)="opened.set(a.rtiNo)">{{ L('Pay the fee', 'రుసుము చెల్లించండి') }}</button>
            } @else {
              <button type="button" class="pj-btn pj-btn-main" (click)="opened.set(a.rtiNo)">{{ L('Open the application', 'దరఖాస్తు తెరవండి') }}</button>
            }
            <button type="button" class="pj-btn pj-btn-secondary" (click)="another()">{{ L('Another application', 'మరో దరఖాస్తు') }}</button>
          </div>
        </pj-confirmation>
      } @else {
        @if (access.isCitizen) {
          <div>
            <button type="button" class="pj-link pj-citizen-back" (click)="navigate.emit('citizen/rti')">{{ L('Back to my RTI applications', 'నా RTI దరఖాస్తులకు తిరిగి') }}</button>
            <h1 class="pj-citizen-title">{{ L('Apply for information', 'సమాచారం కోసం దరఖాస్తు') }}</h1>
            <p class="pj-citizen-lead">{{ L('Under the Right to Information Act 2005. The corporation answers within 30 days.', 'సమాచార హక్కు చట్టం 2005 కింద. కార్పొరేషన్ 30 రోజుల్లో సమాధానం ఇస్తుంది.') }}</p>
          </div>
        }
        <app-rti-apply-form [access]="access" (filed)="filed.set($event)" />
      }
    </div>
    @if (opened()) { <app-rti-drawer [rtiNo]="opened()" [access]="access" (closed)="closeDrawer()" /> }
  `,
})
export class RtiApplyComponent {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly dayText = dayText;
  readonly rupees = rupees;
  readonly feeText = (a: RtiApplication) => feeText(a, this.i18n.lang());
  readonly filed = signal<RtiApplication | null>(null);
  readonly opened = signal('');
  private form = viewChild(RtiApplyFormComponent);

  another(): void {
    this.filed.set(null);
    this.form()?.reset();
  }

  /** Closing the application after paying from the confirmation: the citizen's list is where it lives now. */
  closeDrawer(): void {
    this.opened.set('');
    if (this.access.isCitizen) this.navigate.emit('citizen/rti');
  }
}
