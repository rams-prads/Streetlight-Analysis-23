import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvService } from '../../../core/services/grv.service';
import { thirdPartyTag } from '../rti-utils';
import { RtiThirdPartiesComponent } from './rti-third-parties.component';

describe('Third parties of an RTI application', () => {
  const party = { id: 't1', name: 'A Firm', noticeAt: '2026-12-01T06:00:00', respondBy: '2026-12-11T06:00:00', waiting: true, canRecord: true } as any;
  const app = { rtiNo: 'RTI/1', can: { thirdParty: true }, thirdParties: [party] } as any;
  const sent: any[] = [];

  function make(): RtiThirdPartiesComponent {
    sent.length = 0;
    TestBed.configureTestingModule({
      imports: [RtiThirdPartiesComponent],
      providers: [{ provide: GrvService, useValue: { post: (url: string, body: any) => { sent.push([url, body]); return of(app); } } }],
    });
    const f = TestBed.createComponent(RtiThirdPartiesComponent);
    f.componentRef.setInput('app', app);
    f.detectChanges();
    return f.componentInstance;
  }

  it('asks why they object before saving the answer', () => {
    const c = make();
    c.startAnswer(party);
    c.f.response = 'OBJECTS';
    c.saveAnswer(party);
    expect(sent.length).toBe(0);
    expect(c.err('text')).toContain('why they object');
    c.f.text = 'Our rates are a trade secret';
    c.saveAnswer(party);
    expect(sent[0][0]).toBe('/rti/applications/RTI%2F1/third-parties/t1/answer');
    expect(c.answering()).toBe('');
  });

  it('says where each one stands', () => {
    expect(thirdPartyTag(party).text).toBe('Waiting for their answer');
    expect(thirdPartyTag({ ...party, waiting: false }).text).toBe('No answer in time');
    expect(thirdPartyTag({ ...party, response: 'OBJECTS' }).text).toBe('Objects');
    expect(thirdPartyTag({ ...party, response: 'OBJECTS', outcome: 'GIVEN' }).text).toBe('Given over their objection');
  });
});
