import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';
import { BpmService } from '../../core/services/bpm.service';
import { BpmFind, findLines, findPins, findShapes, findTag, measuredLines, planPicture } from './bpm-drawing';
import { askBody, askShown, askStart } from '../../shared/register';
import { changeAsk, inspectAsk, stageAsk } from './bpm-site-steps';
import { BpmApplyComponent } from './sections/bpm-apply.component';
import { factsOfPlace } from './sections/bpm-place.component';
import { findAsk, surveyAsk } from './sections/bpm-surveys.component';

const M: any = { plotSqm: 200, groundCoverSqm: 100, floorAreas: [], cellarAreas: [], floors: 2, cellars: 0, builtUpSqm: 200, heightM: 6, setbackFrontM: 3, setbackRearM: 1.5, setbackSideM: 1.2, outside: false, parkingSlots: 1, smallestSlotSqm: 12, evSlots: 0, stairs: [1.2], exits: [1.5, 0.9], rainPits: 1, solarSqm: 0, unit: 'M' };
const FIND = (more: any = {}): BpmFind => ({ id: 'f1', surveyNo: 'SV-1', appNo: 'BPA-1', permitNo: 'P-1', name: 'Sai Ganesh', address: null, state: 'OVER', stateText: 'More than the permit', lat: 18, lng: 79, shape: { type: 'Polygon', coordinates: [] }, areaSqm: 402, heightM: null,
  rows: [{ code: 'AREA', en: 'Ground covered', approved: 272, measured: 395, seen: 402, pct: 45.2, state: 'BEYOND' }], limits: [], answer: null, note: null, caseNo: null, answeredBy: null, answeredAt: null, ...more });
const APP = (more: any = {}): any => ({ appNo: 'BPA-1', checklist: [], events: [], stages: [], roadWidthM: 9, heightM: 9, groundCoverSqm: 100, builtUpSqm: 300, setbackFrontM: 3, setbackRearM: 2, setbackSideM: 1.5, nextStage: { code: 'ROOF', en: 'Roof level', measures: 'builtUp' }, ...more });
const S: any = { visits: {}, deviation: { tolerancePct: 5 } };

describe('Building drawings', () => {
  it('turns the plan over, so what is drawn upwards is shown upwards, and frames the whole plot', () => {
    const p = planPicture({ shapes: [{ code: 'PLOT', closed: true, points: [[0, 0], [10, 0], [10, 20], [0, 20]] }, { code: 'BUILDING', closed: true, points: [[1, 2], [9, 2], [9, 12]] }], fronts: [[[0, 0], [10, 0]]] });
    expect(p.paths.map((x) => x.code)).toEqual(['PLOT', 'BUILDING']);
    expect(p.paths[1].d).toBe('M1 -2L9 -2L9 -12Z');
    const [x, y, w, h] = p.box.split(' ').map(Number);
    expect(x).toBeLessThan(0); expect(y).toBeLessThan(-20); expect(x + w).toBeGreaterThan(10); expect(y + h).toBeGreaterThan(0);
    expect(p.key.map((k) => k.code)).toEqual(['PLOT', 'FRONT', 'BUILDING']);
    expect(p.bar).toMatchObject({ x1: 0, x2: 2, text: '2 m' });
  });

  it('puts what was measured in words', () => {
    const l = Object.fromEntries(measuredLines(M).map((x) => [x.label, x.value]));
    expect(l['Built-up area']).toBe('200 sq m on 2 floors');
    expect(l['Ways out']).toBe('2 exits, 0.9 to 1.5 m wide');
    expect(l['Staircases']).toBe('1 staircase, 1.2 m wide');
    expect(l['Cellars']).toBeUndefined();
  });

  function form(drawing: any) {
    const api = { get: () => of({ zones: [], uses: [], staff: false }), post: () => of(null), drawing };
    TestBed.configureTestingModule({ providers: [provideRouter([]), { provide: BpmService, useValue: api }] }).overrideComponent(BpmApplyComponent, { set: { template: '', imports: [] } });
    return TestBed.createComponent(BpmApplyComponent).componentInstance as any;
  }

  it('fills the form from the drawing, sends which drawing it was, and forgets it when it is taken off', () => {
    const c = form(() => of({ id: 'd1', fileName: 'a.dxf', measured: M, report: [] }));
    c.measure(new File(['x'], 'a.dxf'));
    expect([c.m.plotSqm, c.m.heightM, c.m.setbackSideM, c.body().drawingId]).toEqual([200, 6, 1.2, 'd1']);
    c.fill({ lat: 18, lng: 79, plotSqm: 350, sure: { zone: false, road: false } });
    expect(c.m.plotSqm).toBe(200);
    c.takeOff();
    expect(c.body().drawingId).toBeNull();
  });

  it('asks for the unit only when the drawing does not say it', () => {
    const units: string[] = [];
    const c = form((_: File, unit: string) => { units.push(unit); return throwError(() => ({ status: 400, error: { detail: units.length === 1 ? 'The drawing does not say which unit it is drawn in. Choose the unit and send it again.' : 'There is no plot in the drawing.' } })); });
    const f = new File(['x'], 'a.dxf');
    c.measure(f);
    expect(c.unitAsked()).toBe(f);
    c.measure(f, 'FT');
    expect(units).toEqual(['', 'FT']);
    expect(c.unitAsked()).toBeNull();
    expect(c.drawingProblem()).toContain('no plot');
  });

  it('replaces what another plot filled in, and never what a person typed', () => {
    const c = form(null), sure = { zone: false, road: false };
    c.fill({ lat: 1, lng: 1, landNo: 'L-1', address: 'Plot one', sure });
    c.m.address = 'My own words';
    c.fill({ lat: 2, lng: 2, landNo: 'L-2', address: 'Plot two', sure });
    expect([c.m.landNo, c.m.address]).toEqual(['L-2', 'My own words']);
    c.fill({ lat: 3, lng: 3, sure });
    expect(c.m.landNo).toBe('');
  });

  it('trusts the zone and the road only where they were surveyed', () => {
    const a: any = { place: { approximate: false, areaSqm: 240, isPoint: false, upin: 'U-9' }, zone: { code: 'R' }, road: { widthM: 12, approximate: true } };
    expect(factsOfPlace(1, 2, a)).toMatchObject({ zone: 'R', roadWidthM: 12, plotSqm: 240, landNo: 'U-9', sure: { zone: true, road: false } });
    expect(factsOfPlace(1, 2, { ...a, place: { ...a.place, approximate: true } }).sure).toEqual({ zone: false, road: false });
  });
});

describe('Surveys and visits', () => {
  it('says what was seen against the permit, and what was done about it', () => {
    expect(findLines(FIND())[0].value).toBe('402 sq m, 272 sq m permitted (+45.2% at least)');
    expect(findTag(FIND()).text).toBe('More than the permit');
    expect(findTag(FIND({ answer: 'SENT' })).text).toBe('With Town Planning');
    expect(findShapes([FIND(), FIND({ id: 'f2', shape: null })]).map((x) => x.id)).toEqual(['f1']);
    expect(findPins([FIND(), FIND({ id: 'f3', state: 'NO_PERMIT' })]).map((x) => [x.id, x.geometry!.type, !!x.problem])).toEqual([['f1', 'Polygon', false], ['f1', 'Point', false], ['f3', 'Polygon', false], ['f3', 'Point', true]]);
  });

  it('sends a building that is as permitted on only when it surely stands inside a protected area', () => {
    const says = (f: BpmFind) => findAsk(f).fields[0].options!.map((o) => o.value);
    expect(says(FIND())).toEqual(['SENT', 'LEFT']);
    expect(says(FIND({ state: 'OK', limits: [{ name: 'Lake', group: 'WATER', approximate: true, sharePct: 10 }] }))).toEqual(['LEFT']);
    expect(says(FIND({ state: 'OK', limits: [{ name: 'Lake', group: 'WATER', approximate: false, sharePct: 10 }] }))).toEqual(['SENT', 'LEFT']);
    expect(findAsk(FIND()).body!({ answer: 'LEFT', note: 'Measured, it fits' })).toEqual({ answer: 'LEFT', note: 'Measured, it fits' });
  });

  it('leaves the outlines of a survey to the form, which sends them as the collection they came in', () => {
    expect(surveyAsk().body).toBeUndefined();
    expect(surveyAsk().fields.find((f) => f.key === 'features')!.kind).toBe('mapfile');
  });

  it('asks what an encroachment stands on until there is none, and about the part to keep free only where there is one', () => {
    const a = APP({ checklist: [{ code: 'ENCROACH', en: 'No encroachment' }] }), f = inspectAsk(a, S).fields, on = f.find((x) => x.key === 'encroachOn')!;
    expect(on.when!({ c_ENCROACH: false })).toBe(true);
    expect(on.when!({ c_ENCROACH: true })).toBe(false);
    expect(f.some((x) => x.key === 'inLimit')).toBe(false);
    const b = inspectAsk({ ...a, keepFree: ['30 m from the lake'] }, S);
    expect(b.fields.find((x) => x.key === 'inLimit')!.hint).toContain('30 m from the lake');
    expect(b.body!({ c_ENCROACH: false, encroachOn: 'DRAIN', inLimit: true, roadWidthM: 9 })).toMatchObject({ encroachOn: 'DRAIN', site: { inLimit: true } });
  });

  it('sends only the measures that were taken at a stage', () => {
    const ask = stageAsk(APP(), S);
    expect(ask.body!({ measuredSqm: 300, heightM: 10, frontM: '', rearM: null, photos: [] })).toMatchObject({ shape: { heightM: 10 } });
    expect(ask.body!({ measuredSqm: 300, photos: [] })).toMatchObject({ shape: null });
    expect(stageAsk(APP({ nextStage: { code: 'PLINTH', en: 'Plinth', measures: 'groundCover' } }), S).fields.some((f) => f.key === 'heightM')).toBe(false);
  });

  it('says who has it when a stage is too far off the plan for a charge', () => {
    const say = (stage: any) => stageAsk(APP(), S).done!(APP({ stages: [stage] }), {} as any);
    const rows = [{ code: 'AREA', en: 'Built-up area', state: 'OK', pct: 0 }, { code: 'HEIGHT', en: 'Height', state: 'BEYOND', pct: 22.2 }];
    expect(say({ en: 'Roof level', ok: false, deviationPct: 0, penalty: 0, beyond: true, caseNo: 'ENF-7', rows })).toBe('Roof level: off the plan, height by 22.2%. That is too much for a charge, so Town Planning has it as ENF-7.');
    expect(say({ en: 'Roof level', ok: false, deviationPct: 7, penalty: 5000 })).toContain('7% over the plan. Rs 5,000 is charged.');
  });

  it('takes a revised plan as a drawing: the sizes are then not asked, and the drawing is what is sent', () => {
    const app: any = { appNo: 'BPA-1', can: { change: ['REVISE', 'EXTEND'] }, heightM: 9, floors: 3, cellars: 0, builtUpSqm: 351, groundCoverSqm: 117, setbackFrontM: 3, setbackRearM: 2, setbackSideM: 1.5, parkingSlots: 1 };
    const asked: any[] = [], api: any = { drawing: (file: File, unit: string) => { asked.push(unit); return of({ id: 'd1', measured: M }); } };
    const ask = changeAsk(app, { changes: { days: 15, extend: { years: 1, times: 2 }, transferPapers: [] } } as any, api);
    const start = { ...askStart(ask.fields), kind: 'REVISE', reason: 'One floor less' };
    expect(askShown(ask, start).some((f) => f.key === 'heightM')).toBe(true);
    let got: any; ask.fields.find((f) => f.key === 'drawing')!.send!(new File([''], 'new.dxf'), { ...start, unit: 'MM' }).subscribe((r) => (got = r));
    expect(asked).toEqual(['MM']); expect(got).toEqual({ ref: 'd1', name: 'new.dxf: 200 sq m on 2 floors, 6 m tall' });
    const filled = { ...start, drawing: [got] };
    expect(askShown(ask, filled).map((f) => f.key)).toEqual(['kind', 'drawing', 'reason']);
    expect(ask.preview!.ready(filled)).toBe(true); expect(ask.preview!.ready(start)).toBe(false);
    expect(ask.body!(askBody({ ...ask, body: undefined }, filled)).plan).toMatchObject({ drawingId: 'd1', heightM: 9, floors: 3 });
    expect(ask.body!(askBody({ ...ask, body: undefined }, { ...start, heightM: '7' })).plan).toEqual({ heightM: 7, floors: 3, cellars: 0, builtUpSqm: 351, groundCoverSqm: 117, setbackFrontM: 3, setbackRearM: 2, setbackSideM: 1.5, parkingSlots: 1 });
  });
});
