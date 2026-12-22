import { describe, expect, it } from 'vitest';
import {
  dateText, duration, financialYear, inAdvance, kilolitres, moneyExact, moneyShort, moneyWhole, monthRange, monthText,
  percent, plural, roundTo, timeText, toDate,
} from './pj-format';

describe('roundTo', () => {
  it('rounds half away from zero without binary drift', () => {
    expect(roundTo(1.005, 2)).toBe(1.01);
    expect(roundTo(2.5)).toBe(3);
    expect(roundTo(-2.5)).toBe(-3);
  });
});

describe('moneyShort (overviews)', () => {
  it('keeps whole rupees below one lakh', () => {
    expect(moneyShort(27456)).toBe('₹27,456');
    expect(moneyShort(0)).toBe('₹0');
    expect(moneyShort(99999.4)).toBe('₹99,999');
  });
  it('moves to lakh once the rounded amount reaches one lakh', () => {
    expect(moneyShort(99999.6)).toBe('₹1 L');
    expect(moneyShort(191067)).toBe('₹1.9 L');
    expect(moneyShort(200000)).toBe('₹2 L');
    expect(moneyShort(270456)).toBe('₹2.7 L');
  });
  it('moves to crore once the rounded lakh figure reaches 100', () => {
    expect(moneyShort(9996000)).toBe('₹1 Cr');
    expect(moneyShort(27000000)).toBe('₹2.7 Cr');
    expect(moneyShort(12345000000)).toBe('₹1,234.5 Cr');
  });
  it('marks negatives with a minus sign and empties with a dash', () => {
    expect(moneyShort(-191067)).toBe('−₹1.9 L');
    expect(moneyShort(null)).toBe('—');
    expect(moneyShort(Number.NaN)).toBe('—');
  });
});

describe('moneyWhole (staff tables) and moneyExact (bills, receipts, payments)', () => {
  it('uses Indian grouping', () => {
    expect(moneyWhole(18726.81)).toBe('₹18,727');
    expect(moneyWhole(2500000)).toBe('₹25,00,000');
    expect(moneyExact(18726.81)).toBe('₹18,726.81');
    expect(moneyExact(132.67)).toBe('₹132.67');
    expect(moneyExact(2500000)).toBe('₹25,00,000.00');
    expect(moneyExact(1.005)).toBe('₹1.01');
  });
  it('says credit in words', () => {
    expect(inAdvance(-500)).toBe('₹500.00 in advance');
    expect(inAdvance(500, 'whole')).toBe('₹500 in advance');
  });
});

describe('percent', () => {
  it('shows whole numbers', () => {
    expect(percent(84.48)).toBe('84%');
    expect(percent(14.36)).toBe('14%');
    expect(percent(0)).toBe('0%');
    expect(percent(100)).toBe('100%');
  });
  it('never rounds a tiny share to zero or an unfinished one to 100', () => {
    expect(percent(0.4)).toBe('under 1%');
    expect(percent(99.6)).toBe('99%');
    expect(percent(99.4)).toBe('99%');
  });
});

describe('duration, kilolitres, plural', () => {
  it('rounds time down into words', () => {
    expect(duration(510.4)).toBe('21 days');
    expect(duration(24)).toBe('1 day');
    expect(duration(3.6)).toBe('3 hours');
    expect(duration(1)).toBe('1 hour');
    expect(duration(0.75)).toBe('45 minutes');
    expect(duration(0.001)).toBe('1 minute');
    expect(duration(-1)).toBe('—');
  });
  it('shows water use with one decimal', () => {
    expect(kilolitres(14.67)).toBe('14.7 kL');
    expect(kilolitres(15)).toBe('15.0 kL');
  });
  it('writes plurals out', () => {
    expect(plural(1, 'bill')).toBe('1 bill');
    expect(plural(5, 'bill')).toBe('5 bills');
    expect(plural(2, 'property', 'properties')).toBe('2 properties');
  });
});

describe('dates', () => {
  it('reads a date-only string as that day on the device', () => {
    const d = toDate('2026-12-13')!;
    expect([d.getFullYear(), d.getMonth(), d.getDate()]).toEqual([2026, 11, 13]);
    expect(toDate('2026-02-30')).toBeNull();
    expect(toDate('2026-12-22T20:50:59.793')!.toISOString()).toBe('2026-12-22T20:50:59.793Z'); // the server's time is UTC
    expect(toDate('2026-12-22T20:50:59+05:30')!.toISOString()).toBe('2026-12-22T15:20:59.000Z');
    expect(toDate('not a date')).toBeNull();
  });
  it('formats days, months, ranges and financial years', () => {
    expect(dateText('2026-12-13')).toBe('13 Dec 2026');
    expect(dateText('2026-09-01')).toBe('1 Sep 2026');
    expect(monthText('2026-12-02')).toBe('Dec 2026');
    expect(monthRange('2026-10-01', '2027-03-31')).toBe('Oct 2026 – Mar 2027');
    expect(financialYear('2026-12-13')).toBe('2026–27');
    expect(financialYear('2026-03-10')).toBe('2025–26');
    expect(financialYear('2026-04-01')).toBe('2026–27');
    expect(dateText(null)).toBe('—');
  });
  it('uses Telugu month names on Telugu screens', () => {
    const te = dateText('2026-12-13', 'te');
    expect(te.startsWith('13 ')).toBe(true);
    expect(te.endsWith(' 2026')).toBe(true);
    expect(te).not.toContain('Dec');
  });
  it('formats times on the 12-hour clock', () => {
    expect(timeText(new Date(2026, 11, 2, 16, 30))).toBe('4:30 pm');
    expect(timeText(new Date(2026, 11, 2, 0, 5))).toBe('12:05 am');
    expect(timeText(new Date(2026, 11, 2, 12, 0))).toBe('12:00 pm');
  });
});
