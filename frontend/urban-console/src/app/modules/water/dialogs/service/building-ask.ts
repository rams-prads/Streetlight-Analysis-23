import { BulkDetail } from '../../../../core/models/water-service.model';
import { Ask } from '../../../../shared/register';

export const SPLIT_WORDS: Record<string, string> = { AREA: 'By floor area', METER: 'By sub-meters', EQUAL: 'Equally' };

/** The association of a building and how its one bill is shared; for a new building, its bulk connection is named first (SRS WTR-FR-005). */
export function buildingAsk(b: Partial<BulkDetail> | null): Ask {
  return {
    heading: b ? 'Change the association' : 'Register a building', method: 'put', saveText: b ? 'Save' : 'Register it', path: (v) => `/bulk/${encodeURIComponent(b?.consumerNo || v['consumerNo'].trim())}`,
    intro: b ? undefined : 'A building with one bulk connection. The bill goes to the association, or is shared among the homes.',
    fields: [...(b ? [] : [{ key: 'consumerNo', label: 'Consumer number of the bulk connection', kind: 'text' as const, min: 3 }]), { key: 'association', label: 'Association', kind: 'text', min: 3, value: b?.association || '' },
      { key: 'contactName', label: 'Contact person', kind: 'text', optional: true, value: b?.contactName || '' }, { key: 'contactMobile', label: 'Their mobile', kind: 'mobile', optional: true, value: b?.contactMobile || '' },
      { key: 'billTo', label: 'Who gets the bill', kind: 'choice', value: b?.billTo || 'ASSOCIATION', options: [{ value: 'ASSOCIATION', text: 'The association', help: 'One bill for the building' }, { value: 'UNITS', text: 'Each home', help: 'The bill is shared, and every home gets its own part' }] },
      { key: 'splitBy', label: 'How it is shared', kind: 'choice', value: b?.splitBy || 'AREA', when: (v) => v['billTo'] === 'UNITS', options: Object.entries(SPLIT_WORDS).map(([value, text]) => ({ value, text })) }],
    body: ({ consumerNo, ...v }) => ({ ...v, splitBy: v['splitBy'] || b?.splitBy || 'AREA' }), done: () => (b ? 'The association is saved.' : 'The building is registered. Add its homes next.'),
  };
}
