import { Component, inject, input } from '@angular/core';
import { AreaIncident } from '../../../core/models/water.model';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { whenText } from '../call-utils';

/** Problems Water has declared where this connection is, so nobody has to call to ask (SRS WTR-FR-030). */
@Component({
  selector: 'app-water-known-problems',
  standalone: true,
  host: { style: 'display: contents' },
  template: `
    @for (i of incidents(); track i.ref) {
      <p class="pj-citizen-note" role="status">{{ L('We know about this: ', 'ఇది మాకు తెలుసు: ') }}<b>{{ i.title }}</b>. {{ i.etaPassed ? L('The work is taking longer than expected.', 'పనికి అనుకున్నదానికంటే ఎక్కువ సమయం పడుతోంది.') : L('Expected to be fixed by ' + whenText(i.etaAt) + '.', whenText(i.etaAt) + ' లోపు సరిచేస్తాం.') }}</p>
    }
  `,
})
export class WaterKnownProblemsComponent {
  readonly incidents = input.required<AreaIncident[]>();
  private i18n = inject(WaterI18nService);
  readonly whenText = whenText;

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }
}
