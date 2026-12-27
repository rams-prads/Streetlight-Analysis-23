import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { of } from 'rxjs';
import { UchOptions } from '../../core/models/uch.model';
import { UchService } from '../../core/services/uch.service';
import { AskDialogComponent } from '../../shared/register';
import { UchPayComponent } from './portal/uch-pay.component';
import { UchAttendComponent } from './sections/uch-attend.component';
import { rateText } from './sections/uch-rates.component';
import { bookingAsk } from './uch-asks';
import { uchPaper } from './uch-paper';
import { fineAsk, uchSpec } from './uch-registers';
import { billedAs, monthGrid, openText, stateTag, unitsText } from './uch-utils';

const OPTIONS = {
  can: ['parking.attend'], username: 'a', wards: [], cycles: [], collect: { door: ['CASH'], counter: ['CASH'], parking: ['CASH', 'UPI'] }, offences: [{ code: 'LITTER', name: 'Throwing waste' }],
  categories: [{ code: 'SHOP', name: 'Shop', grp: 'SHOP' }, { code: 'VENDOR', name: 'Street vendor', grp: 'VENDOR' }], bookLeadDays: 3, bookAheadDays: 90, policeOver: 500, roadConditions: [], purposes: [], vehicles: [],
} as unknown as UchOptions;

describe('User charges', () => {
  const sent: any[] = [];
  let answers: Record<string, any>;
  let query: Record<string, string>;
  const api = {
    get: (path: string) => of(answers[path] ?? { items: [], total: 0 }),
    post: (path: string, body: any) => { sent.push([path, body]); return of(answers[path] ?? { message: 'Done' }); },
    put: (path: string, body: any) => { sent.push([path, body]); return of({}); },
  };
  const make = (type: any, inputs: any): any => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };
  const real = () => sent.filter(([p]) => p !== '/parking/price');

  beforeEach(() => {
    sent.length = 0;
    query = {};
    answers = { '/parking/places': { items: [{ code: 'P1', name: 'Market Road', isActive: true, bays: [{ code: 'TWO', name: 'Two-wheeler', free: 0 }, { code: 'CAR', name: 'Car', free: 4 }] }], total: 1 } };
    TestBed.configureTestingModule({ providers: [{ provide: UchService, useValue: api }, { provide: ActivatedRoute, useFactory: () => ({ snapshot: { queryParamMap: convertToParamMap(query) } }) }] });
  });

  it('gives a ticket only with a whole vehicle number, in the class that has room', () => {
    const c = make(UchAttendComponent, { o: OPTIONS }).componentInstance;
    expect(c.cls()).toBe('CAR');
    c.no.set('TS03');
    c.give();
    expect(c.err('no')).toContain('whole vehicle number');
    c.no.set('22BH1234AA');
    c.give();
    expect(real()[0][1].vehicleNo).toBe('22BH1234AA');
    sent.length = 0;
    c.no.set('ts 03 ab-1234');
    c.pay.set('UPI');
    c.give();
    expect(c.err('ref')).toBeTruthy();
    expect(real()).toEqual([]);
    c.ref = 'UPI5521';
    c.give();
    expect(real()[0][0]).toBe('/parking/tickets');
    expect(real()[0][1]).toMatchObject({ placeCode: 'P1', vehicleNo: 'TS03AB1234', vehicleClass: 'CAR', mode: 'UPI', reference: 'UPI5521' });
  });

  it('asks for the money of a vehicle that stayed too long before it leaves', () => {
    answers['/parking/tickets/UPT-1'] = { ticketNo: 'UPT-1', vehicleNo: 'TS01AA0001', className: 'Car', placeName: 'Market Road', toLeave: '85.00', leaveWorking: '5 hours', enteredAt: '2026-12-23T09:00:00', paidUntil: '2026-12-23T11:00:00' };
    const f = make(UchAttendComponent, { o: OPTIONS }), c = f.componentInstance;
    c.leave('UPT-1');
    f.detectChanges();
    expect(c.owes()).toBe(true);
    expect(f.nativeElement.textContent).toContain('Take the money and let it out');
    c.letOut();
    expect(real()[0][0]).toBe('/parking/tickets/UPT-1/leave');
  });

  it('shows a citizen what an amount is made of, and sends no part above it', () => {
    query = { type: 'USER', no: 'UC1' };
    answers['/due/USER/UC1'] = { refType: 'USER', refNo: 'UC1', kindText: 'Account', name: 'Kirana', due: '502.50', advance: '0', buckets: { CURRENT: '250.00', ARREAR: '250.00', PENALTY: '2.50' }, parts: [], partAllowed: true, payable: true };
    const c = make(UchPayComponent, { o: OPTIONS }).componentInstance;
    expect(c.makeUp().map((r: any) => r.label)).toEqual(['This bill', 'Older dues', 'Late fee']);
    c.amount = 900;
    c.start();
    expect(c.errors().length).toBe(1);
    expect(real()).toEqual([]);
  });

  it('refuses a fine with no way to know the person again', () => {
    const c = make(AskDialogComponent, { ask: fineAsk(OPTIONS, api as any), api }).componentInstance;
    c.v.set({ ...c.v(), offenceCode: 'LITTER', name: 'P. Naresh', place: 'Bus stand', proof: { photoRef: 'p1', latitude: 18, longitude: 79 } });
    c.save();
    expect(c.errors().map((e: any) => e.text)).toContain('Give a mobile number, a vehicle or an account');
    c.set('mobile', '9000000001');
    expect(c.errors()).toEqual([]);
    expect(real()).toEqual([]);
  });

  it('sends one booking for the hours asked, and not one that ends before it starts', () => {
    const hall: any = { code: 'S1', name: 'Hall', opens: '07:00', closes: '22:00', capacity: 400, groupMonth: 0, purposes: [], conditions: [] };
    const ask = bookingAsk(hall, OPTIONS, api as any);
    expect(ask.intro).toContain('Open 7 am to 10 pm');
    const v = { purpose: 'MEETING', sharePercent: '50', startsAt: '2027-01-10T10:00', endsAt: '2027-01-10T09:00', title: 'Meeting', guests: 80, agrees: true } as any;
    expect(ask.rules!(v)[0][0]).toBe(true);
    expect(ask.rules!({ ...v, endsAt: '2027-01-10T12:00' })[0][0]).toBe(false);
    expect(ask.body!({ ...v, endsAt: '2027-01-10T12:00' })).toMatchObject({ spaceCode: 'S1', sharePercent: 50 });
  });

  it('offers a decision only to somebody who may take it', () => {
    const hooks = { pay: () => undefined, paper: () => undefined, go: () => undefined, labels: () => undefined };
    const row = { state: 'ASKED', kindText: 'Write-off', amount: '2030.00', adjustmentNo: 'UAD-1', reason: 'Shut' };
    const names = (can: string[]) => (uchSpec('changes' as any, { ...OPTIONS, can }, api as any, hooks).actions?.(row) || []).map((a) => a.text);
    expect(names(['adjust.approve'])).toContain('Decide');
    expect(names(['adjust.propose'])).not.toContain('Decide');
  });

  it('prints a receipt in words, never in codes', () => {
    const p = uchPaper('receipt', { receiptNo: 'URC-1', status: 'VALID', amount: '5306.00', receiptDate: '2026-12-23', paymentMode: 'UPI', allocation: { 'CURRENT:WASTE_CHARGE': '250.00', 'FEE:ROAD_PERMIT': '4056.00', 'FEE:DEPOSIT': '1000.00' } });
    const words = JSON.stringify(p);
    expect(words).not.toMatch(/CURRENT|WASTE_CHARGE|ROAD_PERMIT|FEE:/);
    expect(words).toContain('₹5,306');
  });

  it('says rates, hours, units and states in plain words', () => {
    expect(rateText({ basis: 'SLAB', slabBy: 'AREA', minimum: '0', slabs: [{ upTo: 200, amount: '100.00' }, { upTo: null, amount: '250.00' }] })).toBe('₹100 up to 200 sq ft, ₹250 above');
    expect(openText('08:00', '22:30')).toBe('8 am to 10:30 pm');
    expect(openText('00:00', '23:59')).toBe('Day and night');
    expect([unitsText(1, 'tonne'), unitsText(3, 'tonne'), unitsText(3, 'tonne', 'టన్ను', true)]).toEqual(['1 tonne', '3 tonnes', '3 టన్ను']);
    expect(stateTag('PAID', 'Paid', true)).toEqual({ tone: 'problem', text: 'Paid, late' });
    expect(billedAs(OPTIONS).map((x) => x.value)).toEqual(['SHOP']);
  });

  it('lays a month out in whole weeks from Monday', () => {
    const weeks = monthGrid('2026-12-01');
    expect(weeks.every((w) => w.length === 7)).toBe(true);
    expect(weeks[0]).toEqual([null, '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05', '2026-12-06']);
    expect(weeks.flat().filter(Boolean).length).toBe(31);
  });
});
