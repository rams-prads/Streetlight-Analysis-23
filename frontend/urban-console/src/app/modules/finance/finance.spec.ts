import { columnWidths } from './ahead/fin-month-columns.component';
import { FIN_HOME, FIN_NAV } from './finance-nav';
import { FinConsolidation, FinOffice, officeBars, officeByItself, wardsText, withOthersText } from './offices/fin-offices';
import { usesText } from './sections/fin-account-codes.component';
import { nationalSteps } from './sections/fin-national.component';
import { promisedShare } from './sections/fin-staff-liabilities.component';

const office = (id: string, over: Partial<FinOffice> = {}): FinOffice => ({ id, code: id, name: id, isHead: false, isActive: true, wards: [], accounts: [], withOthers: 0, ...over });
const HEAD = office('Head office', { isHead: true });
const EAST = office('East', { wards: [{ id: 'w1', number: 1, name: 'One' }], accounts: [{ id: 'bank', code: '4502', name: 'East bank' }] });
const WEST = office('West', { wards: [{ id: 'w2', number: 2, name: 'Two' }] });

describe('Finance: pages', () => {
  it('gives every page one place in the menu, in both languages', () => {
    const pages = [FIN_HOME, ...FIN_NAV.flatMap((g) => g.items)];
    expect(new Set(pages.map((p) => p.section)).size).toBe(pages.length);
    expect(pages.every((p) => p.en && p.te && (p.hint || p === FIN_HOME))).toBe(true);
    for (const section of ['offices', 'consolidation', 'account-codes', 'staff-liabilities']) expect(pages.some((p) => p.section === section)).toBe(true);
  });
});

describe('Finance: offices', () => {
  it('works out the office of a line the way the books do: the account, then the ward, then head office', () => {
    const all = [HEAD, EAST, WEST];
    expect(officeByItself(all, 'bank', 'w2')).toBe(EAST);
    expect(officeByItself(all, 'rent', 'w2')).toBe(WEST);
    expect(officeByItself(all, 'rent', '')).toBe(HEAD);
    expect(officeByItself([], 'bank', 'w1')).toBeNull();
  });

  it('says how an office stands with the others', () => {
    expect(withOthersText(1500)).toBe('Is owed ₹1,500.00');
    expect(withOthersText(-1500)).toBe('Owes ₹1,500.00');
    expect(withOthersText(0)).toBe('Nothing either way');
    expect(withOthersText(null)).toBe('—');
  });

  it('names a few wards and counts the rest', () => {
    const wards = Array.from({ length: 8 }, (_, i) => ({ id: `${i}`, number: i + 1, name: '' }));
    expect(wardsText(wards)).toBe('Wards 1, 2, 3, 4, 5, 6 and 2 more');
    expect(wardsText(wards.slice(0, 1))).toBe('Ward 1');
    expect(wardsText([])).toBe('');
  });

  it('draws what each office owes to one scale, and nothing when no one owes', () => {
    const report = (owes: number[], owed: number[]) => ({
      kind: 'balance-sheet', offices: [HEAD, EAST, WEST],
      sections: [
        { key: 'LIABILITY', label: 'Liabilities', rows: [{ code: '', name: 'Owed to other offices', values: owes, eliminated: 0, total: 0, between: true }], total: { values: [], eliminated: 0, total: 0 } },
        { key: 'ASSET', label: 'Assets', rows: [{ code: '', name: 'Due from other offices', values: owed, eliminated: 0, total: 0, between: true }], total: { values: [], eliminated: 0, total: 0 } },
      ],
    }) as unknown as FinConsolidation;
    const bars = officeBars(report([0, 300, 100], [400, 0, 0]));
    expect(bars.map((b) => b.width)).toEqual([100, 75, 25]);
    expect(bars[0]).toMatchObject({ owes: 0, owed: 400 });
    expect(officeBars(report([0, 0, 0], [0, 0, 0]))).toEqual([]);
    expect(officeBars(null)).toEqual([]);
  });
});

describe('Finance: pension and leave', () => {
  it('shows how much of what is set aside is promised, never past the whole', () => {
    expect(promisedShare({ held: 1000, promised: 250 })).toBe(25);
    expect(promisedShare({ held: 1000, promised: 1500 })).toBe(100);
    expect(promisedShare({ held: 0, promised: 10 })).toBe(100);
    expect(promisedShare({ held: 0, promised: 0 })).toBe(0);
  });
});

describe('Finance: account codes', () => {
  it('groups what an account is used for by module', () => {
    const use = (moduleName: string, what: string) => ({ module: moduleName, moduleName, what });
    expect(usesText([use('Water', 'Charges (AH-WTR-1201)'), use('Water', 'Meter rent'), use('Property Tax', 'Tax')])).toBe('Water: Charges, Meter rent · Property Tax: Tax');
    expect(usesText(['a', 'b', 'c', 'd', 'e'].map((w) => use('Water', w)))).toBe('Water: a, b, c and 2 more');
    expect(usesText([])).toBe('');
  });
});

describe('Finance: national platform', () => {
  const at = (published: boolean, state: string | null) => nationalSteps(published, state).map((s) => s.at);

  it('shows one step to do next, and goes back to sending when the accounts are returned', () => {
    expect(at(false, null)).toEqual(['now', 'later', 'later']);
    expect(at(true, null)).toEqual(['done', 'now', 'later']);
    expect(at(true, 'SENT')).toEqual(['done', 'done', 'now']);
    expect(at(true, 'RETURNED')).toEqual(['done', 'now', 'later']);
    expect(at(true, 'ACCEPTED')).toEqual(['done', 'done', 'done']);
  });
});

describe('Finance: months under the graph', () => {
  it('keeps the last days of a month readable, and takes the room from the longest stretch', () => {
    expect(columnWidths([90, 10])).toBe('calc(90.000% - max(0px, 128px - 10.000%)) max(128px, 10.000%)');
    expect(columnWidths([60, 10, 30])).toBe('calc(60.000% - max(0px, 128px - 10.000%) - max(0px, 128px - 30.000%)) max(128px, 10.000%) max(128px, 30.000%)');
    expect(columnWidths([])).toBe('');
  });
});
