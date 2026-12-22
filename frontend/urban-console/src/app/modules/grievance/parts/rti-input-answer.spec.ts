import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvService } from '../../../core/services/grv.service';
import { rtiInputTag } from '../rti-utils';
import { RtiInputAnswerComponent } from './rti-input-answer.component';

describe('A department answering a PIO', () => {
  it('needs words, and sends no documents when it does not hold the information', () => {
    const sent: any[] = [];
    TestBed.configureTestingModule({
      imports: [RtiInputAnswerComponent],
      providers: [{ provide: GrvService, useValue: { post: (_: string, body: any) => { sent.push(body); return of({ id: 'i1' }); } } }],
    });
    const f = TestBed.createComponent(RtiInputAnswerComponent);
    f.componentRef.setInput('question', { id: 'i1' });
    f.detectChanges();
    const c = f.componentInstance;
    c.save();
    expect(sent.length).toBe(0);
    c.documents.set([{ ref: 'a.pdf', name: 'a.pdf' }]);
    c.held = false;
    c.answer = 'Ask the revenue wing';
    c.save();
    expect(sent).toEqual([{ held: false, answer: 'Ask the revenue wing', documents: [] }]);
  });

  it('shows a late question as late', () => {
    expect(rtiInputTag({ status: 'ASKED', late: true }).tone).toBe('problem');
    expect(rtiInputTag({ status: 'CLOSED', late: false }).text).toBe('No longer needed');
  });
});
