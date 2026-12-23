import { Component, input } from '@angular/core';
import { PtxEvent } from '../../../core/models/ptx-more.model';
import { dmy } from '../ptx-utils';

const WORDS: Record<string, string> = {
  DRAFTED: 'Prepared', ISSUED: 'Sent', REPLIED: 'Owner replied', HEARING_FIXED: 'Hearing fixed', HEARING_MOVED: 'Hearing moved', HEARD: 'Heard',
  OWNER_ABSENT: 'Owner did not come', DECIDED_CONFIRMED: 'Confirmed', DECIDED_REDUCED: 'Reduced', DECIDED_DROPPED: 'Dropped', CANCELLED: 'Withdrawn',
  PENALTY_ENDED: 'Penalty ended', OPENED: 'Opened', HEARING: 'Next hearing', STAY: 'Stay granted', STAY_LIFTED: 'Stay lifted', HOLD: 'Disputed amount changed',
  ORDER: 'Interim order', CLOSED: 'Closed',
};

/** What happened to a record, newest last. */
@Component({
  selector: 'app-ptx-trail',
  standalone: true,
  template: `
    @if (events().length) {
      <h3 class="ptx-pay-sub">What has happened</h3>
      <ol class="ptx-history">
        @for (e of events(); track $index) {
          <li><b>{{ words(e.action) }}</b> <span class="ptx-cell-note">{{ dmy(e.at) }}, {{ e.actor }}</span>@if (e.remark) { <span>{{ e.remark }}</span> }</li>
        }
      </ol>
    }
  `,
})
export class PtxTrailComponent {
  readonly events = input<PtxEvent[]>([]);
  readonly dmy = dmy;

  words(action: string): string {
    return WORDS[action] || action.replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase());
  }
}
