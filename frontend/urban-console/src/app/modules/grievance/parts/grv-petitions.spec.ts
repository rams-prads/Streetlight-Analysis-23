import { GrvPetition } from '../../../core/models/grv.model';
import { clockText, hearingText, petitionTag } from '../petition-utils';
import { noPetition, petitionBody } from './grv-petition-fields.component';

const petition = (more: Partial<GrvPetition> = {}): GrvPetition => ({ petitionNo: 'P-1', letterDate: null, hearing: null, heardAt: null, direction: null, day: null, ...more });
const day = { id: 'd', heldOn: '2026-12-27', place: 'Council hall', time: '11:00 am', token: 4, presidingName: 'A' };

describe('Petitions and grievance days', () => {
  it('writes times and turns as people say them', () => {
    expect([clockText('10:30'), clockText('00:05'), clockText('12:00'), clockText('16:45')]).toEqual(['10:30 am', '12:05 am', '12:00 pm', '4:45 pm']);
    expect(hearingText({ day })).toContain('turn 4, about 11:00 am, at Council hall');
    expect(hearingText({ day: null })).toBe('Not set');
  });

  it('shows the latest step: the report once one is asked for, the hearing before that', () => {
    expect(petitionTag(petition()).text).toBe('No hearing yet');
    expect(petitionTag(petition({ day })).text).toBe('To be heard');
    expect(petitionTag(petition({ day, hearing: 'ABSENT' })).text).toBe('Did not come');
    expect(petitionTag(petition({ day, hearing: 'HEARD', reportStatus: 'DUE' })).text).toBe('Report asked');
    expect(petitionTag(petition({ day, hearing: 'HEARD', reportStatus: 'RETURNED', reportLate: true }))).toEqual({ tone: 'problem', text: 'Report late' });
    expect(petitionTag(petition({ reportStatus: 'ACCEPTED' })).tone).toBe('done');
  });

  it('sends the scan, and the day only when one is chosen', () => {
    expect(petitionBody({ ...noPetition(), letterRef: 'a.pdf' })).toEqual({ letterRef: 'a.pdf', letterDate: null, dayId: null });
  });
});
