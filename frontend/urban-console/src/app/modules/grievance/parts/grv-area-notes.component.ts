import { Component, inject, input } from '@angular/core';
import { GrvAreaIncident } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { whenText } from '../grv-utils';

/** Problems a module has declared for the area, with the time they should be over, so everyone hears the same (SRS GRV-FR-014). */
@Component({
  selector: 'app-grv-area-notes',
  standalone: true,
  template: `
    @for (i of incidents(); track i.ref) {
      <div class="pj-citizen-note" role="status">
        <p><b>{{ i18n.L('Known problem in the area', 'ప్రాంతంలో తెలిసిన సమస్య') }}: {{ i.title }}</b>&ngsp;<span class="pj-mono">{{ i.ref }}</span></p>
        <p>{{ i.etaPassed ? i18n.L('It was to be fixed by ' + when(i.etaAt) + '. The work is taking longer.', when(i.etaAt) + ' లోపు సరిచేయాల్సింది. పనికి ఎక్కువ సమయం పడుతోంది.')
          : i18n.L('Expected to be fixed by ' + when(i.etaAt) + '.', when(i.etaAt) + ' లోపు సరిచేస్తారు.') }}</p>
      </div>
    }
  `,
})
export class GrvAreaNotesComponent {
  readonly incidents = input.required<GrvAreaIncident[]>();
  readonly i18n = inject(GrvI18nService);
  readonly when = whenText;
}
