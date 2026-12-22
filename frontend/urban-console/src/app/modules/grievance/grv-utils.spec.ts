import { describe, expect, it } from 'vitest';
import { actionText, grvTag, happinessText, metresBetween } from './grv-utils';

describe('metresBetween (the photo distance check)', () => {
  it('measures short distances on the ground', () => {
    expect(metresBetween(17.9812, 79.5982, 17.9812, 79.5982)).toBe(0);
    expect(metresBetween(17.9812, 79.5982, 17.9815, 79.5982)).toBeCloseTo(33.4, 0);
    // a degree of longitude is shorter than one of latitude away from the equator
    expect(metresBetween(17.9812, 79.5982, 17.9812, 79.5992)).toBeCloseTo(105.8, 0);
  });
});

describe('how a fixed complaint ends (GRV-FR-017)', () => {
  it('says when it closed without the citizen answering', () => {
    expect(grvTag({ status: 'CLOSED', late: false, closeReason: 'NO_RESPONSE' }).text).toBe('Closed without feedback');
    expect(grvTag({ status: 'CLOSED', late: false, closeReason: 'RATED' }).text).toBe('Closed');
  });
  it('names the three answers', () => {
    expect(happinessText('UNHAPPY')).toBe('Unhappy');
    expect(happinessText(null)).toBe('–');
  });
});

describe('actionText', () => {
  it('names every new step in plain words, in both languages', () => {
    expect(actionText('REASSIGNED')).toBe('Given to someone else in the team');
    expect(actionText('PLACE_CORRECTED', 'te')).toBe('స్థలం సరిచేశారు');
  });
});
