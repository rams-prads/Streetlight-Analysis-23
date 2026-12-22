import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvAccess, GrvSurvey } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvSurveyFormComponent } from './grv-survey-form.component';

const SURVEY = {
  surveyNo: 'SV-1', titleEn: 'How is your ward?', wardIds: ['w14'], targetPerWard: 5, opensOn: '2026-12-01', closesOn: '2026-12-31', state: 'OPEN',
  questions: [{ id: 'q1', type: 'FACES', en: 'How clean is it?', te: null, options: [] }, { id: 'q2', type: 'CHOICE', en: 'How often?', te: null, options: [{ en: 'Daily', te: null }, { en: 'Less', te: null }] },
    { id: 'q3', type: 'TEXT', en: 'What first?', te: null, options: [] }],
} as unknown as GrvSurvey;
const access = (isCitizen: boolean) => ({ isCitizen, wards: [{ wardId: 'w14', wardNumber: 14, wardName: 'A' }, { wardId: 'w22', wardNumber: 22, wardName: 'B' }] }) as unknown as GrvAccess;

describe('Answering a survey', () => {
  const sent: any[] = [];
  function form(isCitizen: boolean) {
    sent.length = 0;
    TestBed.configureTestingModule({ imports: [GrvSurveyFormComponent], providers: [{ provide: GrvService, useValue: { post: (path: string, body: any) => { sent.push({ path, body }); return of({}); } } }] });
    const f = TestBed.createComponent(GrvSurveyFormComponent);
    f.componentRef.setInput('survey', SURVEY);
    f.componentRef.setInput('access', access(isCitizen));
    f.detectChanges();
    return f;
  }

  it('wants every question but the free text answered, and offers only the wards asked', () => {
    const f = form(true);
    const c = f.componentInstance;
    expect(c.wards().map((w) => w.wardId)).toEqual(['w14']);
    c.ward = 'w14';
    (f.nativeElement.querySelector('.grv-mood-btn.unhappy') as HTMLButtonElement).click();
    c.send();
    expect(c.missing()).toEqual(['q2']);
    expect(sent).toEqual([]);
    c.answers['q2'] = 0; // the first choice is a real answer
    c.send();
    expect(sent[0].body).toEqual({ wardId: 'w14', answers: { q1: 'UNHAPPY', q2: 0 } });
  });

  it('asks staff for a mobile number and keeps the ward for the next person', () => {
    const c = form(false).componentInstance;
    Object.assign(c, { ward: 'w14', answers: { q1: 'HAPPY', q2: 1 } });
    c.send();
    expect(sent).toEqual([]);
    c.mobile = '9848012345';
    c.send();
    expect(sent[0].body).toMatchObject({ channel: 'DOORSTEP', mobile: '9848012345' });
    expect([c.ward, c.mobile, c.answers]).toEqual(['w14', '', {}]);
  });
});
