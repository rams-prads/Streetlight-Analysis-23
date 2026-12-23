import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { WaterAccess } from '../../core/models/water.model';
import { QualityTest, SamplingPoint, TripSlots, WaterSample, WaterTrip } from '../../core/models/water-network.model';
import { WaterService } from '../../core/services/water.service';
import { WaterFaultFormComponent } from './dialogs/losses/water-fault-form.component';
import { WaterPlaceFormComponent } from './dialogs/network/water-place-form.component';
import { WaterResultsFormComponent } from './dialogs/quality/water-results-form.component';
import { WaterSampleFormComponent } from './dialogs/quality/water-sample-form.component';
import { WaterTimesFormComponent } from './dialogs/supply/water-times-form.component';
import { WaterTripDrawerComponent } from './dialogs/trips/water-trip-drawer.component';
import { WaterTripFormComponent } from './dialogs/trips/water-trip-form.component';
import { daysText, everyRow, faultTag, pastMonths, rowText, tripTag } from './network-utils';
import { WATER_NAV, waterAllowed } from './water-nav';

describe('Water network, supply, quality and vehicles', () => {
  const sent: [string, any][] = [];
  const asked: [string, any][] = [];
  let trip: Partial<WaterTrip>;
  let slots: TripSlots;
  let answer: (path: string, query: any) => any;
  const api = {
    get: (path: string, query: any) => { asked.push([path, query]); return of(answer(path, query)); },
    post: (path: string, body: any) => { sent.push([path, body]); return of({ message: 'Done' }); },
    put: (path: string, body: any) => { sent.push([path, body]); return of({ message: 'Done' }); },
  };
  const access = { permissions: [], wards: [{ wardId: 'w14', wardNumber: 14, wardName: 'Subedari' }] } as unknown as WaterAccess;
  const make = (type: any, inputs: any): any => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };
  const fields = (c: any) => c.errors().map((e: any) => e.fieldId);

  beforeEach(() => {
    sent.length = asked.length = 0;
    trip = { bookingNo: 'TNK-1', service: 'TANKER', status: 'BOOKED', slotDate: '2026-12-24', sizeKl: 5, createdBy: 'someone', driverUsername: null, slotStartsAt: '2026-12-24T03:30:00', slotEndsAt: '2026-12-24T06:30:00', charge: '500.00' };
    slots = {
      service: 'TANKER', vehicles: true, days: [{ date: '2026-12-24', slots: [{ code: 'AM', from: '09:00', to: '12:00', left: 0 }] }, { date: '2026-12-25', slots: [{ code: 'AM', from: '09:00', to: '12:00', left: 2 }] }],
      rebookDays: 0, freeBecause: null, payWithinMinutes: 60, categories: [{ code: 'DOMESTIC', nameEn: 'Home', nameTe: 'ఇల్లు' }, { code: 'COMMERCIAL', nameEn: 'Shop', nameTe: 'దుకాణం' }],
      sizes: [{ code: 'T5', en: '5 kL', te: '5 kL', kl: 5, charges: { DOMESTIC: '500.00', COMMERCIAL: '900.00' } }],
    } as unknown as TripSlots;
    answer = (path) => (path === '/trips/slots' ? slots : path.startsWith('/trips/TNK') ? trip : { items: [], total: 0 });
    TestBed.configureTestingModule({ providers: [provideRouter([]), { provide: WaterService, useValue: api }] });
  });

  it('says timetables, faults and months in words', () => {
    expect(daysText([0, 1, 2, 3, 4, 5, 6])).toBe('Every day');
    expect(rowText({ weekdays: [2, 0], from: '06:00', to: '08:30' })).toContain(' to ');
    expect(faultTag({ open: true, late: true, status: 'OPEN' })).toEqual({ tone: 'problem', text: 'Late' });
    expect(pastMonths(2, false, new Date(2027, 0, 5)).map((m) => m.value)).toEqual(['2026-12', '2026-11']);
    expect(tripTag({ status: 'ON_WAY', late: true }).tone).toBe('problem');
  });

  it('asks for every page of a long list', () => {
    answer = (_p, q) => ({ items: Array.from({ length: q.skip === 200 ? 50 : 100 }, (_, i) => q.skip + i), total: 250 });
    let all: number[] = [];
    everyRow<number>(api as unknown as WaterService, '/x').subscribe((r) => (all = r));
    expect(all.length).toBe(250);
    expect(asked.map(([, q]) => q.skip)).toEqual([0, 100, 200]);
  });

  it('tests a failed point again by default, naming the failed sample', () => {
    const point = { pointNo: 'SP-1', name: 'Tap', last: { sampleNo: 'WQS-9', status: 'FAILED' } } as unknown as SamplingPoint;
    const c = make(WaterSampleFormComponent, { point }).componentInstance;
    c.save();
    expect(sent[0][1]).toMatchObject({ pointNo: 'SP-1', reason: 'RETEST', retestOf: 'WQS-9', complaintNo: null });
  });

  it('warns before a failing result is saved, and wants every required test', () => {
    const tests = [{ code: 'CL', en: 'Chlorine', te: '', unit: 'mg/L', low: 0.2, high: 1, required: true, limitText: '0.2 to 1' }, { code: 'EC', en: 'E. coli', te: '', unit: 'count', low: null, high: 0, required: true, limitText: 'none' }] as QualityTest[];
    const f = make(WaterResultsFormComponent, { sample: { sampleNo: 'WQS-1', pointName: 'Tap' } as WaterSample, tests });
    const c = f.componentInstance;
    c.lab = 'City lab';
    c.set('CL', 0.5);
    c.save();
    expect(fields(c)).toEqual(['res-EC']);
    c.set('EC', 3);
    f.detectChanges();
    expect(c.bad()).toEqual(['E. coli']);
    expect(f.nativeElement.textContent).toContain('Save and warn the area');
    c.save();
    expect(sent[0]).toEqual(['/quality/samples/WQS-1/results', { lab: 'City lab', results: [{ code: 'CL', value: '0.5' }, { code: 'EC', value: '3' }], reportRef: null }]);
  });

  it('offers the first day with room, and books only with a size and a time', () => {
    const c = make(WaterTripFormComponent, { access, staff: true }).componentInstance;
    expect(c.day()).toBe('2026-12-25');
    Object.assign(c.f, { name: 'Ravi', mobile: '9876543210', wardId: 'w14', address: 'H.No 1-2' });
    c.save();
    expect(fields(c)).toEqual(['trip-slot']);
    c.slot.set('AM');
    c.save();
    expect(sent[0][1]).toMatchObject({ service: 'TANKER', sizeCode: 'T5', slotDate: '2026-12-25', slotCode: 'AM', channel: 'PHONE', name: 'Ravi', categoryCode: 'DOMESTIC' });
  });

  it('books for the citizen’s own connection without asking who they are', () => {
    const c = make(WaterTripFormComponent, { access, staff: false, who: { consumerNo: 'W-1', mobile: '9876543210', address: 'Here' } }).componentInstance;
    c.slot.set('AM');
    c.save();
    expect(sent[0][1]).toMatchObject({ consumerNo: 'W-1', mobile: '9876543210', channel: 'PORTAL' });
    expect('name' in sent[0][1]).toBe(false);
  });

  it('gives each person only the steps that are theirs', () => {
    const steps = (permissions: string[], username = 'me') => make(WaterTripDrawerComponent, { bookingNo: 'TNK-1', permissions, username }).componentInstance.steps().map((s: any) => s.mode);
    expect(steps(['trip.view'])).toEqual([]);
    expect(steps(['trip.view', 'trip.dispatch'])).toEqual(['send', 'move', 'cancel']);
    trip = { ...trip, status: 'ON_WAY', driverUsername: 'driver' };
    expect(steps(['trip.view', 'trip.drive'])).toEqual([]);
    expect(steps(['trip.view', 'trip.drive'], 'driver')).toEqual(['done']);
  });

  it('lets the driver of a trip leave, and nobody else in the field', () => {
    trip = { ...trip, status: 'SENT', driverUsername: 'driver' };
    const text = (username: string) => make(WaterTripDrawerComponent, { bookingNo: 'TNK-1', permissions: ['trip.view', 'trip.drive'], username }).nativeElement.textContent;
    expect(text('driver')).toContain('I am leaving now');
    expect(text('someone-else')).not.toContain('leaving');
  });

  it('wants a photo and the place before a delivery is done', () => {
    trip = { ...trip, status: 'ON_WAY', driverUsername: 'me' };
    const c = make(WaterTripDrawerComponent, { bookingNo: 'TNK-1', permissions: ['trip.drive'], username: 'me' }).componentInstance;
    c.choose('done');
    c.go();
    expect(sent.length).toBe(0);
    expect([c.err('photo'), c.err('place')].every(Boolean)).toBe(true);
    c.proof.set({ photoRef: 'p.jpg', latitude: 18, longitude: 79.5 });
    c.go();
    expect(sent[0]).toEqual(['/trips/TNK-1/done', { photoRef: 'p.jpg', latitude: 18, longitude: 79.5, kl: null }]);
  });

  it('asks why the plant received less than was collected', () => {
    trip = { ...trip, service: 'DESLUDGING', status: 'COLLECTED', driverUsername: 'me', manifest: { collectedKl: 4 } as any };
    const c = make(WaterTripDrawerComponent, { bookingNo: 'TNK-1', permissions: ['trip.drive'], username: 'me' }).componentInstance;
    c.choose('manifest');
    Object.assign(c.f, { plantNo: 'PL-1', receivedKl: 3, receivedBy: 'Plant' });
    c.proof.set({ photoRef: '', latitude: 18, longitude: 79.5 });
    c.go();
    expect(c.err('note')).toBeTruthy();
    c.f.note = 'Some was spilled';
    c.go();
    expect(sent[0][0]).toBe('/trips/TNK-1/manifest');
  });

  it('names the building a bulk connection serves', () => {
    const c = make(WaterPlaceFormComponent, { consumerNo: 'W-1', place: { how: 'WARD', dma: { id: 'd1' }, serves: 'UNIT' } }).componentInstance;
    expect(c.dmaId).toBe('');  // worked out from its ward, so not fixed by hand
    c.serves = 'BUILDING';
    c.save();
    expect(fields(c)).toEqual(['plc-building']);
  });

  it('creates the leak and timetable forms', () => {
    expect(make(WaterFaultFormComponent, { access }).componentInstance).toBeTruthy();
    expect(make(WaterTimesFormComponent, { start: { area: { id: 'd1', name: 'DMA 14', kind: 'DMA' }, rows: [], note: null, coming: null } }).componentInstance).toBeTruthy();
  });

  it('shows a driver their trips and a citizen their bookings, not the dispatch desk', () => {
    const open = (...p: string[]) => WATER_NAV.flatMap((g) => g.items).filter((i) => ['trips', 'citizen'].includes(i.section) && waterAllowed(i, new Set(p))).map((i) => i.view);
    expect(open('trip.drive')).toEqual(['mine']);
    expect(open('trip.book')).toEqual(['vehicles']);
    expect(open('trip.view', 'trip.dispatch', 'trip.drive', 'trip.book')).toEqual(['bookings', 'tanks', 'fleet']);
  });
});
