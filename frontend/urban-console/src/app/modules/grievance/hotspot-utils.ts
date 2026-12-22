import { GrvHotspot } from '../../core/models/grv.model';
import { plural } from './grv-utils';

type Tone = 'done' | 'info' | 'pending' | 'problem' | 'neutral';

export const HOTSPOT_STATES: { code: GrvHotspot['status']; text: string }[] = [
  { code: 'NEW', text: 'No work ordered yet' }, { code: 'ORDERED', text: 'Work ordered' }, { code: 'DONE', text: 'Work done' }, { code: 'DISMISSED', text: 'Set aside' }, { code: 'QUIET', text: 'Stopped by itself' },
];

/** Where a hotspot stands, in one tag. After the work, whether it helped matters more than that it was done. */
export function hotspotTag(h: Pick<GrvHotspot, 'status' | 'worked' | 'order'>): { tone: Tone; text: string } {
  if (h.status === 'NEW') return { tone: 'problem', text: 'Needs work' };
  if (h.status === 'ORDERED') return h.order?.late ? { tone: 'problem', text: 'Work is late' } : { tone: 'pending', text: 'Work ordered' };
  if (h.status === 'DONE') return h.worked === false ? { tone: 'problem', text: 'Still coming' } : h.worked ? { tone: 'done', text: 'Solved' } : { tone: 'info', text: 'Work done' };
  return { tone: 'neutral', text: h.status === 'QUIET' ? 'Stopped by itself' : 'Set aside' };
}

/** What happened after the work, in a sentence. */
export function afterText(h: Pick<GrvHotspot, 'worked' | 'complaintsAfter' | 'quietDays'>): string {
  if (h.complaintsAfter) return `${plural(h.complaintsAfter, 'complaint')} since the work was done: it has not solved the problem.`;
  if (h.worked) return `No complaint in ${plural(h.quietDays ?? 0, 'day')} since the work. It looks solved.`;
  return h.quietDays ? `No complaint in the ${plural(h.quietDays, 'day')} since the work. It is still too early to call it solved.` : 'The work was finished today. Complaints from now on are counted here.';
}
