import { changeText, driverText, ends, monthChoices, valueText } from '../insight-utils';

describe('Good governance and the happiness index, in words', () => {
  it('says whether a change is good, not only which way it went', () => {
    expect(changeText({ change: 3.2, unit: '%', better: 'up' })).toEqual({ text: 'Up 3.2 points', tone: 'good' });
    expect(changeText({ change: 2, unit: 'days', better: 'down' })).toEqual({ text: 'Up 2 days', tone: 'bad' });
    expect(changeText({ change: 0, unit: '%', better: 'up' })!.tone).toBe('same');
    expect(changeText({ change: null, unit: '%', better: 'up' })).toBeNull();
  });

  it('never shows a zero for something that is not known', () => {
    expect(valueText({ value: null, unit: '%', state: 'NONE' })).toBe('Nothing yet');
    expect(valueText({ value: null, unit: '%', state: 'NOT_CONNECTED' })).toBe('Not connected');
    expect(valueText({ value: 0, unit: '%', state: 'OK' })).toBe('0%');
    expect(valueText({ value: 1, unit: 'days', state: 'OK' })).toBe('1 day');
  });

  it('does not put a ward among both the best and the worst', () => {
    const rows = [90, 80, 70, 60, 50, 40, 30].map((score) => ({ key: String(score), name: '', answers: 9, net: 0, score }));
    expect(ends(rows).best.length).toBe(5);
    expect(ends(rows).worst.map((r) => r.score)).toEqual([30, 40]);
    expect(ends(rows.slice(0, 3)).worst).toEqual([]);
  });

  it('gives the months and the reasons', () => {
    expect(monthChoices(3, new Date(2026, 0, 31)).map((m) => m.code)).toEqual(['2026-01', '2025-12', '2025-11']);
    expect(driverText({ touch: 'COMPLAINT', key: 'X', name: 'X', unhappy: 3, late: 2, reopened: 0 })).toBe('3 unhappy answers: 2 fixed late');
  });
});
