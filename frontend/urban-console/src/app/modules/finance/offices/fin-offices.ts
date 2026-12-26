import { moneyExact } from '../../../shared/format/pj-format';

/** One office that keeps its own accounts, as `/offices` answers. */
export interface FinOffice {
  id: string;
  code: string;
  name: string;
  isHead: boolean;
  isActive: boolean;
  wards: { id: string; number: number; name: string }[];
  accounts: { id: string; code: string; name: string }[];
  /** More than nothing is owed to it by the other offices, less is owed by it; null for those who do not see the books. */
  withOthers: number | null;
}

/** What a voucher line must carry, as `/code-rules` answers. */
export interface FinCodeRules {
  functionary: 'OFF' | 'OPTIONAL' | 'REQUIRED';
  ward: 'OPTIONAL' | 'REQUIRED';
  officesFrom: string | null;
  hasHead: boolean;
  used: boolean;
}

export interface FinConsolidationRow { code: string; name: string; values: number[]; eliminated: number; total: number; between: boolean; }
export interface FinConsolidation {
  kind: string; title: string; yearId: string; yearCode: string; to: string; fundName: string; since?: string;
  offices: { id: string; code: string; name: string; isHead: boolean }[];
  sections: { key: string; label: string; rows: FinConsolidationRow[]; total: { label?: string; values: number[]; eliminated: number; total: number } }[];
  eliminated: number; ok: boolean;
}

/** The office a line goes to when nobody names one: the one that keeps the account, else the ward's, else head office. */
export function officeByItself(offices: FinOffice[], accountId: string | null | undefined, wardId: string | null | undefined): FinOffice | null {
  return (accountId && offices.find((o) => o.accounts.some((a) => a.id === accountId)))
    || (wardId && offices.find((o) => o.wards.some((w) => w.id === wardId)))
    || offices.find((o) => o.isHead) || null;
}

/** An office's account with the others, in words. */
export function withOthersText(amount: number | null | undefined): string {
  if (amount === null || amount === undefined) return '—';
  if (!amount) return 'Nothing either way';
  return amount > 0 ? `Is owed ${moneyExact(amount)}` : `Owes ${moneyExact(-amount)}`;
}

/** "Wards 1, 2, 5" up to a few, then how many more. */
export function wardsText(wards: FinOffice['wards'], show = 6): string {
  if (!wards.length) return '';
  const first = wards.slice(0, show).map((w) => w.number).join(', ');
  return `${wards.length === 1 ? 'Ward' : 'Wards'} ${first}${wards.length > show ? ` and ${wards.length - show} more` : ''}`;
}

export interface OfficeBar { name: string; owes: number; owed: number; width: number; }

/** What each office owes or is owed, as bars either side of a middle line, from the balance sheet of every office. */
export function officeBars(c: FinConsolidation | null): OfficeBar[] {
  if (!c || c.kind !== 'balance-sheet') return [];
  const row = (key: string) => c.sections.find((s) => s.key === key)?.rows.find((r) => r.between)?.values ?? c.offices.map(() => 0);
  const owes = row('LIABILITY'), owed = row('ASSET');
  const most = Math.max(0, ...owes, ...owed);
  return !most ? [] : c.offices.map((o, i) => ({ name: o.name, owes: owes[i], owed: owed[i], width: Math.round((Math.max(owes[i], owed[i]) / most) * 1000) / 10 }));
}
