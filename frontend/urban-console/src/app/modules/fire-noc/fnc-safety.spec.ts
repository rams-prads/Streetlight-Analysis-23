import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { FncService } from '../../core/services/fnc.service';
import { FncInspectComponent, measureHolds } from './dialogs/fnc-inspect.component';
import { buildingNext, buildingTag, dueText } from './fnc-safety';
import { caseStep } from './parts/fnc-case.component';
import { buildingAsk, caseAsk, dayAfter, fireAsk, groundOf, noticeAsk, publishAsk, renewAsk } from './fnc-steps';
import { dateTimeText, fncNext, fncTrack } from './fnc-utils';
import { todo } from './sections/fnc-dashboard.component';
import { hurdles } from './sections/fnc-map.component';
import { lastDay } from './sections/fnc-report.component';

const A = (more: any = {}): any => ({ appNo: 'FNC-1', buildingName: 'Lakshmi Towers', kind: 'FINAL', status: 'SCRUTINY', checklist: [], events: [], fee: 100, feePaidAt: 'x', ...more });
const make = (type: any, inputs: any) => {
  const f = TestBed.createComponent<any>(type);
  Object.entries(inputs).forEach(([k, v]) => f.componentRef.setInput(k, v));
  f.detectChanges();
  return f;
};
const about = (more: any = {}): any => ({ heading: 'Hotel', items: [{ code: 'EXIT', en: 'Exits clear', ok: null }, { code: 'TANK', en: 'Water tank', ok: null, measure: { en: 'Water held', unit: 'litres', least: 5000 } }], lat: 17.98, lng: 79.6, radiusM: 100, slackM: 60, uploadTo: '/buildings/B1', path: '/visits/V1/report', application: false, ...more });

describe('Fire NOC: an application', () => {
  it('waits for the answer while a question is open', () => {
    const a = A({ queries: [{ id: '1', question: 'Where is the second stair?', askedAt: '2026-12-20T00:00:00', answeredAt: null }] });
    expect(fncNext(a).title).toBe('Waiting for the applicant’s answer');
    expect(fncNext(a, true).text).toBe('Where is the second stair?');
    expect(fncNext(A({ queries: [{ id: '1', question: 'x', askedAt: 'x', answeredAt: 'x' }] }), true).title).not.toContain('asks');
  });

  it('stops at the certificate when the NOC is taken back', () => {
    expect(fncTrack(A({ status: 'WITHDRAWN' })).map((s) => s.state)).toEqual(['done', 'done', 'done', 'done', 'stop']);
    expect(fncNext(A({ status: 'WITHDRAWN' }), true).tone).toBe('problem');
  });

  it('does not ask for a renewal that is on its way', () => {
    expect(fncNext(A({ status: 'ISSUED', expiresInDays: 20, renewedBy: 'FNC-2' })).title).toBe('A renewal is on its way');
    expect(fncNext(A({ status: 'ISSUED', expiresInDays: -3, validUntil: '2026-12-20' }), true).title).toContain('Ended on');
  });

  it('sends an emptied box as nothing stored, not as unchanged', () => {
    expect(renewAsk({ appNo: 'FNC-1', name: 'X', validUntil: null, hazardous: 'LPG' }).body!({ hazardousStorage: '' })).toEqual({ hazardousStorage: '' });
  });
});

describe('Fire NOC: an inspection', () => {
  const open = (more: any = {}) => {
    const sent: any[] = [];
    TestBed.configureTestingModule({ providers: [{ provide: FncService, useValue: { post: (p: string, b: any) => { sent.push([p, b]); return of({}); }, pending: () => 0 } }] });
    return { c: make(FncInspectComponent, { about: about(more) }).componentInstance, sent };
  };

  it('lets the figure decide', () => {
    expect(measureHolds({ least: 5000 } as any, 4999)).toBe(false);
    expect(measureHolds({ most: 30 } as any, 30)).toBe(true);
    const { c } = open();
    c.measured(c.about().items[1], '4000');
    expect(c.seen()['TANK'].ok).toBe(false);
  });

  it('saves nothing until every measure is marked and there is proof of being there', () => {
    const { c, sent } = open();
    c.save();
    expect(c.errors().map((e: any) => e.fieldId)).toEqual(['m-EXIT', 'm-TANK', 'fi-photos', 'fi-spot']);
    expect(sent.length).toBe(0);
  });

  it('asks why when it is recorded from far away', () => {
    const { c, sent } = open();
    c.put('EXIT', { ok: true });
    c.measured(c.about().items[1], '6000');
    c.photos.set(['p1']);
    c.spot.set({ lat: 18.0, lng: 79.6, accuracyM: 10 });
    c.save();
    expect(c.errors()[0].fieldId).toBe('fi-remark');
    c.remark.set('Road closed');
    c.save();
    expect(sent[0][0]).toBe('/visits/V1/report');
    expect(sent[0][1].found.TANK).toEqual({ ok: true, note: null, reading: 6000, photo: null });
  });

  it('records an application’s inspection as its own step', () => {
    const { c, sent } = open({ application: true, lat: null, lng: null, path: '/applications/FNC-1/actions' });
    c.put('EXIT', { ok: false });
    c.measured(c.about().items[1], '6000');
    c.save();
    expect(sent[0][1].action).toBe('INSPECT');
    expect(sent[0][1].checklist).toEqual({ EXIT: false, TANK: true });
  });
});

describe('Fire NOC: a building', () => {
  const B = (more: any = {}): any => ({ buildingNo: 'B1', name: 'Hotel', state: 'OK', noc: 'VALID', openFindings: 0, lateFindings: 0, can: {}, findings: [], visits: [], audits: [], cases: [], fires: [], ...more });

  it('puts being sealed before anything else', () => {
    expect(buildingTag(B({ state: 'SEALED' })).tone).toBe('problem');
    expect(buildingTag(B()).tone).toBe('done');
    expect(buildingNext(B({ noc: 'ENDED' }), true).tone).not.toBe('done');
  });

  it('counts only the measures the owner still has to put right', () => {
    expect(buildingNext(B({ openFindings: 2, fixedFindings: 1 }), true).title).toBe('1 safety measure to put right');
    expect(buildingNext(B({ openFindings: 1, fixedFindings: 1 }), true).title).toBe('The fire cell looks again');
  });

  it('puts the step a case waits for first, and none while a notice is running', () => {
    const c = (can: any, next: any): any => ({ name: 'Hotel', can, next, notices: [] });
    expect(caseStep(c({ notice: true }, { en: 'First notice', code: 'FIRST' }))?.text).toBe('Give the first notice');
    expect(caseStep(c({ order: true }, { en: 'Order', code: 'ORDER' }))?.text).toBe('Order it closed');
    expect(caseStep({ ...c({ order: true, notice: true }, { en: 'First notice', code: 'FIRST' }), danger: true })?.text).toBe('Order it closed');
    expect(caseStep(c({ close: true }, { en: 'Final notice', code: 'FINAL' }))).toBeNull();
    expect(caseStep(null)).toBeNull();
  });

  it('says the year of a time that is not from this year', () => {
    expect(dateTimeText('2019-11-04T07:12:00Z')).toContain('2019');
    expect(dateTimeText(new Date().toISOString())).not.toContain(String(new Date().getFullYear()));
  });

  it('chooses the ground the record already shows', () => {
    expect(groundOf({ lateFindings: 2, noc: 'ENDED' } as any)).toBe('OVERDUE');
    expect(groundOf({ lateFindings: 0, noc: 'NONE' } as any)).toBe('NO_NOC');
    expect(caseAsk(B({ noc: 'ENDED' })).fields[0].value).toBe('ENDED');
  });

  it('needs a photo of a notice that is pasted, and sends one photo', () => {
    const ask = noticeAsk({ caseNo: 'C1', buildingNo: 'B1', text: 'Fix the exits', next: { en: 'First notice', days: 15 } } as any);
    expect(ask.rules!({ servedHow: 'PASTED', photo: [] })[0][0]).toBe(true);
    expect(ask.rules!({ servedHow: 'HAND', photo: [] })[0][0]).toBe(false);
    expect(ask.body!({ photo: ['a', 'b'] })['photo']).toBe('a');
  });

  it('shows a building that is not public yet, and takes off one that is', () => {
    expect(publishAsk({ caseNo: 'C1', publicFrom: null } as any).body!({})).toEqual({ on: true });
    expect(publishAsk({ caseNo: 'C1', publicFrom: '2026-12-01' } as any).body!({})).toEqual({ on: false });
  });

  it('will not take an engine that came before the call', () => {
    const rules = fireAsk(null, {} as any).rules!({ at: '2026-12-20T10:00', reachedAt: '2026-12-20T09:55', outAt: '2026-12-20T11:00' });
    expect(rules.map((r) => r[0])).toEqual([true, false]);
    expect(fireAsk(null, {} as any).body!({ shape: { type: 'Point', coordinates: [79.6, 17.9] }, place: 'x' })).toEqual({ place: 'x', lat: 17.9, lng: 79.6 });
  });

  it('says how late something is', () => {
    expect(dueText('2026-12-20', -1)).toBe('1 day late');
    expect(dueText('2026-12-20', 0)).toBe('Due today');
    expect(dayAfter(1, new Date(2026, 11, 31))).toBe('2027-01-01');
  });
});

describe('Fire NOC: the whole city', () => {
  it('lists only what waits, late things first', () => {
    const list = todo({ buildings: 9, withoutNoc: 3, visitsDue: 2, visitsLate: 1, saidFixed: 1, toAccept: 0, cases: 0, auditsDue: 0, firesToReview: 0 } as any);
    expect(list.map((t) => t.go)).toEqual(['visits', 'measures?view=FIXED', 'buildings?view=NO_NOC']);
    expect(list[1].text).toBe('measure said to be put right');
  });

  it('names what stands in the way of the fire brigade', () => {
    const r: any = { engineRoadM: 6, goodMinutes: 5, lateMinutes: 10, hydrantReachM: 500 };
    expect(hurdles({ timely: 'LATE', minutes: 14, engineRoad: false, roadWidthM: 4, roadApprox: true, hydrantNear: false, hydrantM: 1200, waterProblem: null } as any, r)).toEqual(['An engine needs about 14 minutes', 'The road is about 4 m wide; an engine needs 6 m', 'The nearest working hydrant is 1.2 km away']);
    expect(hurdles({ timely: 'GOOD', engineRoad: null, hydrantNear: true, hydrantState: 'GOOD', waterProblem: null } as any, r)).toEqual([]);
  });

  it('fills the register form in from a trade licence', () => {
    const values = (trade?: any) => Object.fromEntries(buildingAsk(null, trade).fields.map((f: any) => [f.key, f.value]));
    expect(values({ name: 'Ganesh Lodge', occupancy: 'HOTEL', address: 'Market road', areaSqm: 337.6, ownerName: 'G. Rao', ownerMobile: '9848000000', upin: null, licenceNo: 'TL-1' }))
      .toMatchObject({ name: 'Ganesh Lodge', occupancy: 'HOTEL', address: 'Market road', builtUpSqm: 338, ownerName: 'G. Rao', licenceNo: 'TL-1' });
    expect(values()).toMatchObject({ occupancy: '', licenceNo: '' });
  });

  it('ends a report on the last day of the month, never after today', () => {
    expect(lastDay('2026-02-01', new Date(2026, 11, 29))).toBe('2026-02-28');
    expect(lastDay('2026-12-01', new Date(2026, 11, 29))).toBe('2026-12-29');
  });
});
