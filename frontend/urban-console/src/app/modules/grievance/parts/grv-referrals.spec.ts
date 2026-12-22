import { letterSummary } from '../referral-utils';
import { noReferral, referBody } from './grv-refer-fields.component';

describe('Complaints sent by representatives', () => {
  it('says in one sentence how the complaints stand', () => {
    expect(letterSummary({ open: 1, late: 0, done: 0, since: null })).toBe('1 complaint you sent is still open.');
    expect(letterSummary({ open: 3, late: 1, done: 2, since: '2026-11-20T10:00:00' }))
      .toBe('3 complaints you sent are still open, 1 of them past the date promised, and 2 have been finished since our last letter.');
    expect(letterSummary({ open: 0, late: 0, done: 1, since: null })).toBe('1 complaint you sent has been finished.');
  });

  it('sends only what was filled in about the letter', () => {
    expect(referBody({ ...noReferral(), representativeId: 'r1', letterNo: ' WC14/22 ' })).toEqual({ representativeId: 'r1', letterNo: 'WC14/22', letterDate: null, letterRef: null });
  });
});
