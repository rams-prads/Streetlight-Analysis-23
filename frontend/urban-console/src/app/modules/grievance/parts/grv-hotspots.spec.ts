import { afterText, hotspotTag } from '../hotspot-utils';

describe('Where a hotspot stands', () => {
  const h = (x: object) => ({ status: 'DONE', worked: null, order: null, complaintsAfter: 0, quietDays: 3, ...x }) as any;

  it('says after the work whether it helped, not only that it was done', () => {
    expect(hotspotTag(h({})).text).toBe('Work done');
    expect(hotspotTag(h({ worked: false })).tone).toBe('problem');
    expect(hotspotTag(h({ worked: true })).text).toBe('Solved');
    expect(hotspotTag(h({ status: 'ORDERED', order: { late: true } })).text).toBe('Work is late');
  });

  it('does not call it solved too early', () => {
    expect(afterText(h({}))).toContain('too early');
    expect(afterText(h({ worked: true, quietDays: 31 }))).toContain('solved');
    expect(afterText(h({ complaintsAfter: 2, worked: false }))).toContain('2 complaints since');
    expect(afterText(h({ quietDays: 0 }))).toContain('finished today');
  });
});
