import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { of } from 'rxjs';
import { UchOptions } from '../../core/models/uch.model';
import { UchService } from '../../core/services/uch.service';
import { allRows, cellForSheet, tableOf } from '../../shared/register/register-export';
import { bayUrl, cleanBay, rememberBay, takeBay } from './bay-link';
import { UchChartComponent, scaleOf } from './parts/uch-chart.component';
import { UchMark, groupMarks, middleOf } from './parts/uch-city-map.component';
import { UchMineComponent } from './portal/uch-mine.component';
import { UchMineListComponent } from './portal/uch-mine-list.component';
import { greeting, workOf } from './sections/uch-home.component';
import { bookingAsk } from './uch-asks';
import { uchSpec } from './uch-registers';
import { dayFrom } from './uch-utils';

const O = { can: ['parking.view', 'users.view'], wards: [], cycles: [], collect: {}, categories: [], parkingZones: [], parkingKinds: [], purposes: [], eventLeadDays: 10, bookLeadDays: 3, bookAheadDays: 90, policeOver: 500 } as unknown as UchOptions;
const HOOKS = { pay: () => {}, paper: () => {}, go: () => {}, labels: () => {} } as any;

describe('User charges: lists taken away', () => {
  it('fetches every row that matches, in the list’s order', () => {
    const asked: number[] = [];
    let got: number[] = [];
    allRows<number>((p) => { asked.push(p.skip); return of({ items: Array.from({ length: Math.min(100, 250 - p.skip) }, (_, i) => p.skip + i), total: 250, ...p }); }).subscribe((r) => (got = r));
    expect(asked).toEqual([0, 100, 200]);
    expect(got).toEqual(Array.from({ length: 250 }, (_, i) => i));
  });

  it('writes sums as numbers and never as a formula', () => {
    expect(cellForSheet('₹1,24,500.50', true)).toBe('124500.50');
    expect(cellForSheet('– ₹250', true)).toBe('-250');
    expect(cellForSheet('=HYPERLINK("x")', false)).toBe('\'=HYPERLINK("x")');
    expect(cellForSheet('16 of 84', true)).toBe('16 of 84');
  });

  it('puts the quieter line and the state in columns of their own', () => {
    const t = tableOf(uchSpec('accounts', O, {} as any, HOOKS), [{ name: 'Asha', userNo: 'UC1', address: 'Road 1', wardNumber: 4, categoryName: 'House', status: 'ACTIVE', due: '30', sourceText: 'Property Tax' }]);
    expect(t.heads.length).toBe(t.rows[0].length);
    expect(t.rows[0]).toContain('UC1');
    expect(t.rows[0].at(-1)).toBe('Owes ₹30');
  });
});

describe('User charges: screens', () => {
  let answers: Record<string, any>;
  const api = { get: (p: string) => of(answers[p] ?? { items: [], total: 0 }), post: (p: string) => of(answers[p] ?? {}), pending: () => 0 };
  const make = (type: any, inputs: any) => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };
  beforeEach(() => {
    answers = {};
    TestBed.configureTestingModule({ providers: [{ provide: UchService, useValue: api }, { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: convertToParamMap({}) } } }] });
  });

  it('draws a scale that ends at or above the highest column', () => {
    for (const most of [7, 250, 967, 158000, 1040000]) {
      const s = scaleOf(most);
      expect(s[0]).toBe(0);
      expect(s.at(-1)!).toBeGreaterThanOrEqual(most);
      expect(s.length).toBeLessThanOrEqual(6);
    }
    expect(scaleOf(0)).toEqual([0, 1]);
  });

  it('reads the chart out with the arrow keys, and keeps a table of it', () => {
    const f = make(UchChartComponent, { columns: [{ label: 'Sep', name: 'Sep 2026', values: [100, 80] }, { label: 'Oct', name: 'Oct 2026', values: [200, 150] }], series: ['Billed', 'Received'], about: 'Billed and received' });
    const plot: HTMLElement = f.nativeElement.querySelector('.uc-plot');
    plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    f.detectChanges();
    expect(f.nativeElement.querySelector('.uc-tip').textContent).toContain('Oct 2026');
    plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    f.detectChanges();
    expect(f.nativeElement.querySelector('.uc-tip').textContent).toContain('₹80');
    expect(f.nativeElement.querySelectorAll('tbody tr').length).toBe(2);
  });

  it('shows map marks that would touch as one, and loses none', () => {
    const mark = (id: string, lng: number): UchMark => ({ id, kind: 'parking', lat: 0, lng, title: id, text: '', go: '' });
    const g = groupMarks([mark('a', 0), mark('b', 40), mark('c', 300)], (m) => ({ x: m.lng, y: 0 }));
    expect(g.map((x) => x.marks.map((m) => m.id))).toEqual([['a', 'b'], ['c']]);
    expect(middleOf({ type: 'Polygon', coordinates: [[[0, 0], [2, 0], [2, 4], [0, 4], [0, 0]]] } as any)).toEqual({ lng: 1, lat: 2 });
    expect(middleOf(null)).toBeNull();
  });

  it('puts late work first within each kind', () => {
    const w = workOf([{ page: 'bookings', state: 'ASKED', text: 'bookings to decide', count: 2, late: 0 }, { page: 'disputes', state: 'OPEN', text: 'disputes to answer', count: 3, late: 2 }, { page: 'bookings', state: 'CHECK', text: 'places to check', count: 1, late: 0 }]);
    expect(w.map((k) => k.name)).toEqual(['Requests to decide', 'On the street']);
    expect(w[0].tasks.map((t) => t.label)).toEqual(['Disputes to answer', 'Bookings to decide']);
    expect(w[0].tasks[0].tag).toBe('3, 2 late');
    expect([greeting(9), greeting(13), greeting(19)]).toEqual(['Good morning', 'Good afternoon', 'Good evening']);
  });

  it('does not say how full a contractor’s parking is', () => {
    const s = uchSpec('parking', O, {} as any, HOOKS), place = { code: 'P', name: 'Lot', isActive: true, allBays: 40, insideAll: 0, bays: [], runBy: 'CONTRACTOR' };
    expect(s.tag(place).text).toBe('Counted by the contractor');
    expect(s.columns.find((c) => c.meter)!.meter!(place)).toBeNull();
    expect(s.columns.find((c) => c.meter)!.meter!({ ...place, runBy: 'CITY', insideAll: 10 })).toBe(25);
  });

  it('warns of a road event while a booking is made, and does not stop it', () => {
    answers['/bookings/price'] = { charge: '100', total: '100', free: true, problem: null, warnings: ['A procession passes at 5 pm.'] };
    const s = { code: 'H', name: 'Hall', opens: '06:00', closes: '22:00', capacity: 100, purposes: [], conditions: [], groupMonth: null } as any;
    let seen: any;
    bookingAsk(s, O, api as any).preview!.load({}).subscribe((p) => (seen = p));
    expect(seen.warn).toEqual(['A procession passes at 5 pm.']);
    expect(seen.problem).toBeUndefined();
  });

  it('gives a citizen one sum to pay, with what is late first', () => {
    answers['/mine/home'] = { accounts: [], parked: [], coming: [], facts: { freeBays: 9, freePlaces: 1, spaces: 4, nextPickup: null }, waiting: [
      { refType: 'USER', refNo: 'U1', title: 'Shop', amount: '250', by: dayFrom(5), pay: true }, { refType: 'FINE', refNo: 'F1', title: 'Fine', amount: '100', by: dayFrom(-3), pay: true }, { refType: 'BOOKING', refNo: 'B1', title: 'Add the permission', amount: null, by: null, pay: false }] };
    const c = make(UchMineComponent, { o: O });
    expect(c.componentInstance.owed()).toBe(350);
    expect(c.componentInstance.toPay().map((w: any) => w.refNo)).toEqual(['F1', 'U1']);
    expect(c.nativeElement.querySelector('.uch-topay').textContent).toContain('1 is late');
    expect(c.componentInstance.tiles().length).toBe(5);
    expect(c.nativeElement.textContent).toContain('9 bays free now at 1 place');
  });

  it('says what to do before there is a first permit', () => {
    const f = make(UchMineListComponent, { o: O, what: 'permits' });
    expect(f.nativeElement.querySelectorAll('.uch-steps li').length).toBe(3);
  });
});

describe('User charges: the code at a parking bay', () => {
  it('opens its own place once, and nothing else', () => {
    expect(bayUrl('PK-22', 'https://city')).toBe('https://city/park/PK-22');
    expect(cleanBay('../login')).toBe('');
    rememberBay('pk-22', 1000);
    expect(takeBay(2000)).toBe('PK-22');
    expect(takeBay(2000)).toBe('');
    rememberBay('PK-22', 0);
    expect(takeBay(31 * 60 * 1000)).toBe('');
  });
});
