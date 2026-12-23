import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';
import { ConnectionDetail, WaterAccess } from '../../core/models/water.model';
import { BulkDetail, CitizenServiceAnswer, WaterHearing } from '../../core/models/water-service.model';
import { WaterService } from '../../core/services/water.service';
import { Ask, askBody, AskDialogComponent, askProblems, askStart, WorkRegisterComponent } from '../../shared/register';
import { applicationFacts, applicationTypeText } from './dialogs/application-panel/application-panel.component';
import { changeAsk, changeKinds, sewerOnlyAsk, temporaryAsk } from './dialogs/service/application-asks';
import { WaterBuildingDrawerComponent } from './dialogs/service/water-building-drawer.component';
import { noticeAsk, specialReadingAsk, WaterCitizenNoticesComponent } from './dialogs/service/water-citizen-notices.component';
import { hearingAsk, Kind, serviceSpec } from './sections/service/service-registers';
import { WaterDoorBillComponent } from './sections/service/water-door-bill.component';
import { WATER_NAV, waterAllowed } from './water-nav';

describe('Sewerage, buildings and the other services of a connection', () => {
  const sent: [string, string, any][] = [];
  let answer: (path: string, query?: any) => any;
  const call = (how: string) => (path: string, body: any) => { sent.push([how, path, body]); return of(answer(path)); };
  const api = { get: (path: string, q: any) => of(answer(path, q)), post: call('post'), put: call('put'), upload: () => of({ ref: 'photo-1' }), searchConnections: () => of({ items: [], total: 0 }) };
  const access = {
    permissions: ['connection.edit', 'sewer.manage', 'spot.bill', 'spot.collect', 'bulk.read', 'hearing.report'], wards: [{ wardId: 'w22', wardNumber: 22, wardName: 'Balasamudram' }],
    categories: [{ code: 'DOMESTIC', nameEn: 'Home', nameTe: 'ఇల్లు' }, { code: 'NON_DOMESTIC', nameEn: 'Shop', nameTe: 'దుకాణం' }], pipeSizes: [15, 20], temporaryMaxDays: 180,
  } as unknown as WaterAccess;
  const home = { consumerNo: 'W-1', consumerName: 'Ravi', status: 'ACTIVE', isMetered: true, categoryCode: 'DOMESTIC', pipeSizeMm: 15, wardId: 'w22', service: { sewer: null, sewerAvailable: true, relatedTo: null, related: [] } } as unknown as ConnectionDetail;
  const make = (type: any, inputs: any): any => {
    const f = TestBed.createComponent<any>(type);
    Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
    f.detectChanges();
    return f;
  };
  const text = (f: any) => f.nativeElement.textContent as string;
  /** The body a form sends once these answers are given; fails when one is missing. */
  const body = (ask: Ask, v: any) => {
    const all = { ...askStart(ask.fields), ...v };
    expect(askProblems(ask, all)).toEqual([]);
    return askBody(ask, all);
  };

  beforeEach(() => {
    sent.length = 0;
    answer = () => ({ items: [], total: 0 });
    TestBed.configureTestingModule({ providers: [provideRouter([]), { provide: WaterService, useValue: api }] });
  });

  it('checks a form, sends it once, and stays open when refused', () => {
    const ask: Ask = { heading: 'Test', saveText: 'Save', path: '/x', fields: [{ key: 'why', label: 'Why', kind: 'long', min: 5 }, { key: 'paid', label: 'Amount', kind: 'money', min: 1, when: (v) => v['why'].length > 5 }] };
    const refuse = { ...api, post: () => throwError(() => ({ status: 400, error: { detail: 'Too late.' } })) };
    const f = make(AskDialogComponent, { ask, api: refuse });
    const c = f.componentInstance;
    c.save();
    expect(c.errors().map((e: any) => e.fieldId)).toEqual(['why']);
    c.set('why', 'Because it rained');
    c.set('paid', '12.50');
    expect(askBody(ask, c.v())).toEqual({ why: 'Because it rained', paid: '12.50' });
    c.save();
    f.detectChanges();
    expect(text(f)).toContain('Too late.');
  });

  it('offers only what fits the connection, and asks for a meter conversion the right way round', () => {
    const kinds = changeKinds(home).map((k) => k.kind);
    expect(kinds).toContain('SEWER_CONNECTION');
    expect(kinds).not.toContain('TEMP_RECONNECTION');
    expect(changeKinds({ ...home, status: 'CLOSED' })).toEqual([]);
    const flat = { ...home, service: { ...home.service!, relatedTo: { kind: 'UNIT' } } } as unknown as ConnectionDetail;
    expect(changeKinds(flat).map((k) => k.kind)).not.toContain('PIPE_SIZE_CHANGE');
    expect(body(changeAsk('METER_CONVERSION', home, access), { consent: true })).toMatchObject({ appType: 'METER_CONVERSION', consumerNo: 'W-1', isMetered: false, consent: true, channel: 'COUNTER' });
    expect(body(changeAsk('PART_CONNECTION', home, access), { label: 'Shop', categoryCode: 'NON_DOMESTIC', areaSqft: '250', isMetered: 'NO', consent: true })).toMatchObject({ areaSqft: 250, pipeSizeMm: 15, isMetered: false });
    expect(askProblems(changeAsk('OWNER_CHANGE', home, access), askStart(changeAsk('OWNER_CHANGE', home, access).fields)).map((p) => p.fieldId)).toEqual(['applicantName', 'mobileNumber', 'documents', 'consent']);
  });

  it('files temporary and sewer-only connections', () => {
    const who = { applicantName: 'Sai Builders', mobileNumber: '9000000601', wardId: 'w22', address: 'Plot 4, Main road', consent: true };
    const event = body(temporaryAsk(access), { ...who, purpose: 'EVENT', eventNo: 'EV-9', validFrom: '2099-01-01', validTo: '2099-01-05' });
    expect(event).toMatchObject({ appType: 'TEMP_CONNECTION', permitNo: 'EV-9', pipeSizeMm: 15, isMetered: true });
    expect(event).not.toHaveProperty('eventNo');
    const sewer = body(sewerOnlyAsk(access), { ...who, categoryCode: 'DOMESTIC' });
    expect(sewer).toMatchObject({ appType: 'SEWER_CONNECTION', plotAreaSqm: null });
    expect(sewer).not.toHaveProperty('consumerNo');
  });

  it('says what an application asks for in words', () => {
    expect(applicationTypeText('SHIFTING')).toBe('Move the connection');
    const facts = applicationFacts({ appType: 'METER_CONVERSION', details: { toMetered: false, roadCuttingMetres: 4 }, roadCut: { cutNo: 'RC-1', state: 'ASKED', stateText: 'Asked', permissionNo: null } } as any, (c) => c);
    expect(facts.map((x) => `${x.label}: ${x.value}`)).toEqual(['Meter: To be taken out', 'Road to cut: 4 m', 'Road permission: RC-1: Asked']);
  });

  it('opens every list, and each of its forms can be drawn', () => {
    for (const kind of ['sewer', 'sewer-areas', 'temporary', 'holders', 'road-cuts', 'hearings', 'settlement', 'special'] as Kind[]) {
      const spec = serviceSpec(kind, access, api as unknown as WaterService);
      const f = make(WorkRegisterComponent, { spec, api });
      expect(text(f)).toContain(spec.emptyHeading);
      for (const add of spec.add || []) expect(askStart(add.ask!().fields)).toBeTruthy();
    }
  });

  it('asks for the reduced amounts only when the order reduces them', () => {
    const ask = hearingAsk('decide', { caseNo: 'WSC-1', purpose: 'TAMPER', penalty: 5000, assessedCharge: 900 } as WaterHearing);
    expect(body(ask, { outcome: 'DROPPED', orderText: 'The seal was old.' })).toEqual({ outcome: 'DROPPED', orderText: 'The seal was old.' });
    expect(body(ask, { outcome: 'REDUCED', orderText: 'First time only.', penalty: '1000' })).toMatchObject({ penalty: '1000', charge: '900' });
    expect(askProblems(ask, { ...askStart(ask.fields), outcome: 'REDUCED', orderText: 'First time only.', penalty: '9000' }).map((p) => p.fieldId)).toEqual(['penalty']);
  });

  it('reads the sub-meters of a building', () => {
    const unit = { consumerNo: 'W-2', label: 'Flat 101', holderName: 'Lakshmi', areaSqft: 1100, areaPercent: 100, lastReading: 10, reading: null, consumptionKl: null, due: 0 };
    answer = () => ({ consumerNo: 'W-9', association: 'Heights', status: 'ACTIVE', billTo: 'UNITS', splitBy: 'METER', cycle: '2026-12', cycleBillNo: null, units: [unit], toRead: 1, withoutArea: 0, due: 0 }) as unknown as BulkDetail;
    const c = make(WaterBuildingDrawerComponent, { consumerNo: 'W-9', permissions: access.permissions }).componentInstance;
    c.type('W-2', '14.5');
    c.saveReadings();
    expect(sent[0]).toEqual(['post', '/bulk/W-9/readings', { readings: [{ consumerNo: 'W-2', value: '14.5' }] }]);
  });

  it('takes a door payment with its reference, once', () => {
    const c = make(WaterDoorBillComponent, { access }).componentInstance;
    c.who.set({ consumerNo: 'W-1' });
    c.answer.set({ billed: true, bill: null, dues: { netPayable: 240 }, modes: ['UPI', 'CASH'] });
    expect(c.due()).toBe(240);
    Object.assign(c, { amount: 240, mode: 'UPI' });
    c.take();
    expect(c.err('door-ref')).toContain('reference');
    c.reference = '6001';
    c.take();
    expect(sent.length).toBe(1);
    expect(sent[0][2]).toMatchObject({ amount: '240.00', mode: 'UPI', referenceNo: '6001' });
    expect(sent[0][2].idempotencyKey.length).toBeGreaterThan(7);
  });

  it('shows a consumer the notice, the offer and nothing they need not see', () => {
    const service = { sewer: null, temporary: null, cases: [], combinedBill: false, notice: { orderNo: 'N-1', until: '2026-12-30', dues: 6000, answered: false }, offer: { pay: 5000, due: 6000, waive: 1000, until: '2027-01-31' }, specialReading: { fee: 100, canAsk: true, wantedOn: null } } as unknown as CitizenServiceAnswer;
    const f = make(WaterCitizenNoticesComponent, { service, consumerNo: 'W-1', mobile: '9' });
    expect(text(f)).toContain('Answer the notice');
    expect(text(f)).toContain('Pay and settle');
    f.componentRef.setInput('service', { ...service, notice: { ...service.notice!, answered: true }, offer: null });
    f.detectChanges();
    expect(text(f).trim()).toBe('');
    expect(body(noticeAsk('notice', 'N-1', '9000000101'), { reply: 'I paid on Monday.' })).toMatchObject({ mobile: '9000000101', documents: [] });
    expect(body(specialReadingAsk('W-1', '', 100), { reason: 'Moving out' })).toMatchObject({ consumerNo: 'W-1' });
  });

  it('puts door billing in the reader’s menu and sewerage in the officer’s', () => {
    const items = WATER_NAV.flatMap((g) => g.items);
    const door = items.find((i) => i.section === 'door-bill')!;
    expect(waterAllowed(door, new Set(['spot.bill']))).toBe(true);
    expect(waterAllowed(items.find((i) => i.view === 'sewer')!, new Set(['spot.bill']))).toBe(false);
  });
});
