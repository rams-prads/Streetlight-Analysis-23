import { GrvKind, GrvRequestType, GrvSubcategory } from '../../core/models/grv.model';

/** What sort of request it is (SRS GRV-FR-009), in the order they are offered. RTI applications have their own register. */
export const REQUEST_TYPES: { value: GrvRequestType; en: string; te: string }[] = [
  { value: 'COMPLAINT', en: 'Complaint', te: 'ఫిర్యాదు' },
  { value: 'SERVICE_REQUEST', en: 'Service request', te: 'సేవా అభ్యర్థన' },
  { value: 'INFORMATION', en: 'Question', te: 'ప్రశ్న' },
  { value: 'SUGGESTION', en: 'Suggestion', te: 'సూచన' },
];

export function requestTypeText(v: string | null | undefined, lang: 'en' | 'te' = 'en'): string {
  const x = REQUEST_TYPES.find((r) => r.value === v);
  return x ? x[lang] : '–';
}

/** Words typed with commas between them, as the server keeps them. */
export function splitWords(v: string): string[] {
  return (v || '').split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
}

/** "48 hours" or "15 days": hours are read more easily as days from three days on. */
export function limitText(hours: number): string {
  return hours >= 72 && hours % 24 === 0 ? `${hours / 24} days` : hours === 1 ? '1 hour' : `${hours} hours`;
}

/** What differs from the kind, under a sub-category's name: "12 hours · Service request". Empty when it follows the kind. */
export function subNote(s: GrvSubcategory): string {
  return [s.slaHours ? limitText(s.slaHours) : '', s.requestType ? requestTypeText(s.requestType) : '', s.isActive ? '' : 'not in use'].filter(Boolean).join(' · ');
}

/** The sub-categories in use, for one line in the list. */
export function subNames(k: GrvKind): string {
  return k.subcategories.filter((s) => s.isActive).map((s) => s.nameEn).join(', ');
}

