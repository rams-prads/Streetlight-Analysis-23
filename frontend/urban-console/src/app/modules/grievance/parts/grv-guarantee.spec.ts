import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvGuaranteeCase } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvGuaranteeDecideComponent } from './grv-guarantee-decide.component';

describe('Deciding a penalty under the services guarantee law', () => {
  const sent: any[] = [];
  const late = { id: 'c1', ticketNo: 'G-1', daysLate: 2, penalty: 500, status: 'TO_DECIDE' } as GrvGuaranteeCase;

  function form(): GrvGuaranteeDecideComponent {
    sent.length = 0;
    TestBed.configureTestingModule({
      imports: [GrvGuaranteeDecideComponent],
      providers: [{ provide: GrvService, useValue: { post: (_: string, body: any) => { sent.push(body); return of({ ...late, status: body.decision }); } } }],
    });
    const f = TestBed.createComponent(GrvGuaranteeDecideComponent);
    f.componentRef.setInput('case', late);
    f.detectChanges();
    return f.componentInstance;
  }

  it('imposes the law’s own amount without a reason', () => {
    form().save();
    expect(sent).toEqual([{ decision: 'IMPOSED', amount: null, reason: null, orderRef: null }]);
  });

  it('asks for a reason before a lower amount, or none', () => {
    const c = form();
    c.amount = 100;
    c.save();
    expect(sent.length).toBe(0);
    expect(c.error()).toContain('less than');
    c.decision = 'WAIVED';
    c.save();
    expect(sent.length).toBe(0);
    c.reason = 'The road was flooded that week';
    c.save();
    expect(sent[0]).toEqual({ decision: 'WAIVED', amount: null, reason: 'The road was flooded that week', orderRef: null });
  });
});
