import { GrvArticle } from '../../core/models/grv.model';

export const ARTICLE_KINDS: { code: GrvArticle['kind']; text: string }[] = [
  { code: 'FAQ', text: 'A question and its answer' },
  { code: 'GUIDE', text: 'A guide to a service' },
  { code: 'CHECKLIST', text: 'Papers to bring' },
];

/** Services whose page an article can lead to: the modules citizens use today. */
export const SERVICES: { code: string; text: string }[] = [
  { code: 'PTX', text: 'Property tax' }, { code: 'WTR', text: 'Water' }, { code: 'TRL', text: 'Trade licences' }, { code: 'UCH', text: 'User charges' },
  { code: 'BPM', text: 'Building permissions' }, { code: 'FNC', text: 'Fire NOC' }, { code: 'TPL', text: 'Town planning' }, { code: 'GRV', text: 'Complaints and RTI' },
];

export function articleKind(code: string): string {
  return ARTICLE_KINDS.find((k) => k.code === code)?.text || code;
}

/** Papers as typed: one on each line, "English | Telugu". */
export function papersFromText(text: string): GrvArticle['documents'] {
  return text.split('\n').map((l) => l.split('|')).filter(([en]) => en.trim()).map(([en, te]) => ({ en: en.trim(), te: te?.trim() || null }));
}

export function papersToText(papers: GrvArticle['documents']): string {
  return papers.map((p) => (p.te ? `${p.en} | ${p.te}` : p.en)).join('\n');
}
