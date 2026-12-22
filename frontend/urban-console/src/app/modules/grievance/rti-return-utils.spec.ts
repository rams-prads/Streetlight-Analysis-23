import { returnCsv, returnParts, returnTag } from './rti-return-utils';

describe('RTI returns', () => {
  const appeal = { opening: 0, received: 1, allowed: 1, partly: 0, dismissed: 0, closing: 0 };
  const row = { opening: 1, received: 4, transferred: 1, granted: 0, partly: 1, refused: 1, late: 0, closing: 2 };
  const r: any = {
    period: '2026-27-Q1', label: 'April to June 2026', from: '2026-04-01', to: '2026-06-30', status: 'FILED', filedOn: '2026-07-10', reference: 'GW/41, RTI',
    figures: {
      applications: { ...row, deemedRefusals: 0, lifeLiberty: 1, bpl: 1, thirdPartyNotices: 0 }, grounds: [{ code: '8(1)(j)', count: 2 }],
      appeals: { first: appeal, second: { ...appeal, received: 0, allowed: 0 } }, charges: { application: 30, copies: 12.5 },
      penalties: { count: 0, amount: 0, recovered: 0, disciplinary: 0 }, units: [{ code: 'H', nameEn: '=Health', nameTe: null, ...row }],
    },
  };

  it('puts every figure in the file, money with paise, and never a formula', () => {
    const csv = returnCsv(r);
    expect(csv).toContain('Reference,"GW/41, RTI"');
    expect(csv).toContain('Copies and other costs,12.50');
    expect(csv).toContain('Section 8(1)(j),2');
    expect(csv).toContain("'=Health,1,4,1,0,1,1,0,2");
  });

  it('balances: open at the start plus received equals what was closed plus what is open', () => {
    const [opening, received, transferred, granted, partly, refused, closing] = returnParts(r.figures)[0].rows.map((x) => x.value);
    expect(opening + received).toBe(transferred + granted + partly + refused + closing);
  });

  it('says where a return stands', () => {
    expect(returnTag({ status: 'TO_FILE', late: true }).text).toBe('Late');
    expect(returnTag({ status: 'RUNNING', late: false }).text).toBe('Not ended yet');
  });
});
