import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { GrvThing } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { thingItem, thingTag } from '../status-utils';
import { GrvStatusLookupComponent } from './grv-status-lookup.component';

const thing = (x: Partial<GrvThing>): GrvThing => ({
  moduleCode: 'PTX', kind: 'DUES', number: 'P-1', title: 'Property tax', text: 'Property tax is due.', place: null, amountDue: null, dueOn: null,
  overdue: false, needsYou: false, finished: false, finishedAt: null, ...x,
});
const en = (s: string) => s;

describe('Where things stand', () => {
  it('says late before to pay, and never calls a clear account in progress', () => {
    expect(thingTag(thing({ amountDue: 10, overdue: true }), en).text).toBe('Late');
    expect(thingTag(thing({ amountDue: 10 }), en).text).toBe('To pay');
    expect(thingTag(thing({}), en).text).toBe('Nothing to do');
    expect(thingTag(thing({ kind: 'APPLICATION' }), en).text).toBe('In progress');
    expect(thingItem(thing({ amountDue: 1890, dueOn: '2026-03-31', overdue: true }), en).value).toBe('₹1,890.00, was due 31 Mar 2026');
  });

  function lookup(staff: boolean) {
    const sent: any[] = [];
    TestBed.configureTestingModule({
      imports: [GrvStatusLookupComponent],
      providers: [{ provide: GrvService, useValue: { post: (_: string, b: any) => { sent.push(b); return of(thing({ holder: 'Ravi K', mobileMasked: '******3210' })); } } }],
    });
    const f = TestBed.createComponent(GrvStatusLookupComponent);
    f.componentRef.setInput('staff', staff);
    f.detectChanges();
    return { f, c: f.componentInstance, sent };
  }

  it('checks the mobile before asking, and does not show a citizen whose record it is', () => {
    const { f, c, sent } = lookup(false);
    c.number = 'P-1';
    c.mobile = '12345';
    c.ask();
    expect(sent.length).toBe(0);
    c.mobile = '9876543210';
    c.ask();
    f.detectChanges();
    expect(sent[0]).toEqual({ number: 'P-1', mobile: '9876543210' });
    expect(f.nativeElement.textContent).not.toContain('Ravi K');
  });

  it('shows the desk whose record it is', () => {
    const { f, c, sent } = lookup(true);
    c.number = 'P-1';
    c.channel = 'CALL_CENTRE';
    c.ask();
    f.detectChanges();
    expect(sent[0]).toEqual({ number: 'P-1', channel: 'CALL_CENTRE' });
    expect(f.nativeElement.textContent).toContain('Ravi K');
  });
});
