import { PjTone } from '../../shared/ui';
import { GrvPetition } from '../../core/models/grv.model';
import { dayText } from './grv-utils';

/** "10:30" as people say it: "10:30 am". */
export function clockText(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'am' : 'pm'}`;
}

/** Where a petition stands, in one tag: the report comes before the hearing, being the later step. */
export function petitionTag(p: GrvPetition): { tone: PjTone; text: string } {
  switch (p.reportStatus) {
    case 'DUE': return p.reportLate ? { tone: 'problem', text: 'Report late' } : { tone: 'pending', text: 'Report asked' };
    case 'RETURNED': return p.reportLate ? { tone: 'problem', text: 'Report late' } : { tone: 'pending', text: 'Report sent back' };
    case 'SUBMITTED': return { tone: 'info', text: 'Report to review' };
    case 'ACCEPTED': return { tone: 'done', text: 'Report accepted' };
  }
  if (p.hearing === 'HEARD') return { tone: 'done', text: 'Heard' };
  if (p.hearing === 'ABSENT') return { tone: 'pending', text: 'Did not come' };
  return p.day ? { tone: 'info', text: 'To be heard' } : { tone: 'pending', text: 'No hearing yet' };
}

/** "27 Dec 2026, turn 4, about 11:00 am, at Council hall". */
export function hearingText(p: Pick<GrvPetition, 'day'>): string {
  return p.day ? `${dayText(p.day.heldOn)}, turn ${p.day.token}, about ${p.day.time}, at ${p.day.place}` : 'Not set';
}
