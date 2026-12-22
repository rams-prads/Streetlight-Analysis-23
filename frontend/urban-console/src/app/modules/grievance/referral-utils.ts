import { GrvStatusLetter } from '../../core/models/grv.model';
import { plural } from './grv-utils';

/** The offices a representative can hold, as the register and the letters name them. */
export const OFFICES = [
  { code: 'COUNCILLOR', text: 'Ward Councillor' }, { code: 'MAYOR', text: 'Mayor' }, { code: 'MLA', text: 'MLA' }, { code: 'MLC', text: 'MLC' },
  { code: 'MP', text: 'MP' }, { code: 'MINISTER', text: 'Minister' }, { code: 'OTHER', text: 'Public representative' },
];

/** The letter's opening sentence: how many are open, late and finished. */
export function letterSummary(l: Pick<GrvStatusLetter, 'open' | 'late' | 'done' | 'since'>): string {
  const parts: string[] = [];
  if (l.open) parts.push(`${plural(l.open, 'complaint')} you sent ${l.open === 1 ? 'is' : 'are'} still open${l.late ? `, ${l.late} of them past the date promised` : ''}`);
  if (l.done) parts.push(`${l.open ? l.done : plural(l.done, 'complaint you sent', 'complaints you sent')} ${l.done === 1 ? 'has' : 'have'} been finished${l.since ? ' since our last letter' : ''}`);
  return parts.length ? `${parts.join(', and ')}.` : '';
}

export const SENT_BY: { [k: string]: string } = { HAND: 'by hand', POST: 'by post', EMAIL: 'by e-mail' };
