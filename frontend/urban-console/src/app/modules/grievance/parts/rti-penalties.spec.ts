import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvService } from '../../../core/services/grv.service';
import { penaltyTag } from '../rti-utils';
import { RtiPenaltiesComponent } from './rti-penalties.component';

describe('Recording a penalty from the Information Commission', () => {
  const app = { rtiNo: 'RTI/1', appeals: [{ appealNo: 'AP/2', can: { penalty: true } }], penalties: [] } as any;
  const sent: any[] = [];

  function make(): RtiPenaltiesComponent {
    sent.length = 0;
    TestBed.configureTestingModule({
      imports: [RtiPenaltiesComponent],
      providers: [{ provide: GrvService, useValue: {
        get: () => of({ officers: [{ username: 'pio', name: 'The PIO' }], perDay: 250, maximum: 25000 }),
        post: (url: string, body: any) => { sent.push([url, body]); return of(app); } } }],
    });
    const f = TestBed.createComponent(RtiPenaltiesComponent);
    f.componentRef.setInput('app', app);
    f.detectChanges();
    const c = f.componentInstance;
    c.start();
    Object.assign(c.f, { orderRef: 'SIC/88', reason: 'Late, with no reason given' });
    return c;
  }

  it('keeps the amount within what the Act allows', () => {
    const c = make();
    c.f.amount = 25001;
    c.save();
    expect(c.err('amount')).toContain('most the Act allows');
    c.f.amount = 3000;
    c.f.days = 10;
    c.save();
    expect(c.err('amount')).toContain('10 days');
    expect(sent.length).toBe(0);
    c.f.amount = 2500;
    c.save();
    expect(sent[0][0]).toBe('/rti/appeals/AP%2F2/penalties');
    expect(sent[0][1].officerUsername).toBe('pio');
  });

  it('takes an order that only recommends disciplinary action', () => {
    const c = make();
    c.save();
    expect(sent.length).toBe(0);
    c.f.disciplinary = true;
    c.save();
    expect(sent[0][1].amount).toBe(0);
    expect(penaltyTag({ status: 'IMPOSED', amount: 0 }).text).toBe('Action recommended');
  });
});
