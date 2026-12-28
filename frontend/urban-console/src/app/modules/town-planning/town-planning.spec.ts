import { UrlSegment } from '@angular/router';
import { of } from 'rxjs';
import { tplPage, tplPublicPage } from '../../app.routes';
import { TplOptions } from '../../core/models/tpl.model';
import { tableOf } from '../../shared/register/register-export';
import { factsOfPlace } from '../building-permissions/sections/bpm-place.component';
import { hoverText } from './parts/tpl-map-text';
import { askHas, asCollection, readShapes } from '../../shared/register';
import { planWork, queueLink } from './sections/tpl-home.component';
import { moneyBars, standText } from './sections/tpl-report.component';
import { lacksText, levelOf, shortOf } from './sections/tpl-wards.component';
import { factText } from './public/tpl-public-ask.component';
import { heldText } from './public/tpl-public-layouts.component';
import { TPL_PUBLIC_NAV } from './public/tpl-public.component';
import { drawnHere } from '../gis/gis-drawn';
import { scaleOf } from '../user-charges/parts/uch-chart.component';
import { objectAsk } from './portal/tpl-draft-plans.component';
import { roadMarks } from './sections/tpl-road.component';
import { linesOf, reportBody, reportProblems } from './parts/tpl-drive-report.component';
import { LRS_COLUMNS, cellsOf, readLrsList } from './parts/tpl-lrs-list.component';
import { fieldsOf, openAsk, previewOf, previewReady, stepAsk, whenOf } from './tpl-fields';
import { TPL_CITIZEN_NAV, TPL_NAV } from './tpl-nav';
import { outlineOf } from './tpl-paper';
import { TPL_LISTS, TplList, driveTag, goodsAsk, linkOf, roadWorkAsk, transferAsk, useAsk, pieceAsk, siteAsk, streetAsk, streetDecideAsk, tplSpec } from './tpl-registers';
import { awayText, can, caseTag, metres, pieceKey } from './tpl-utils';

const O = { can: ['plans.view', 'plans.manage', 'cases.work', 'rules.approve'], wards: [{ id: 'w1', number: 1, name: 'One' }], kinds: [{ kind: 'CERTIFICATE', name: 'Land-use certificate' }], areaKinds: [], groups: [], payModes: [], adjustKinds: [], adverts: { kinds: [{ code: 'HOARDING', name: 'Hoarding' }], zones: [{ code: 'MAIN', name: 'Main roads' }], apartM: 50 } } as unknown as TplOptions;
const HOOKS = { go: () => {}, paper: () => {}, ask: () => {}, load: () => {}, areaKinds: () => [], points: () => [], roads: () => of([]), ready: () => of([]), tdrKinds: () => of([]), api: { post: () => of({ plots: [], areaSqm: 0, buildings: 0, strip: null }) } } as any;
const url = (path: string) => path.split('/').map((p) => new UrlSegment(p, {}));

describe('Town planning: pages', () => {
  it('knows its own addresses and nobody else’s', () => {
    expect(tplPage(url('modules/tpl/check'))?.posParams?.['section'].path).toBe('check');
    expect(tplPage(url('modules/tpl/applications/TLC-1'))?.posParams?.['view'].path).toBe('TLC-1');
    expect(tplPage(url('modules/trl/check'))).toBeNull();
    expect(tplPage(url('modules/tpl/a/b/c'))).toBeNull();
  });

  it('gives every page one place in the menu, and a permission', () => {
    for (const nav of [TPL_NAV, TPL_CITIZEN_NAV]) {
      const pages = nav.flatMap((g) => g.items);
      expect(new Set(pages.map((p) => p.section)).size).toBe(pages.length);
      expect(pages.every((p) => p.en && p.te && p.hint && p.permission.length)).toBe(true);
    }
    expect(can(O, 'plans.view')).toBe(true);
    expect(can(O, 'tdr.approve')).toBe(false);
    expect(can(null, 'plans.view')).toBe(false);
  });

  it('describes each list fully, with as many cells as headings', () => {
    for (const kind of TPL_LISTS) {
      const spec = tplSpec(kind as TplList, O, HOOKS);
      expect(spec.path.startsWith('/')).toBe(true);
      expect(spec.one && spec.many && spec.emptyHeading).toBeTruthy();
      expect(tableOf(spec, []).heads.length).toBeGreaterThan(1);
    }
  });
});

describe('Town planning: forms', () => {
  const FIELD = { key: 'reason', label: 'Reason', labelTe: 'కారణం', kind: 'long', hint: 'Say why', when: { how: ['A', 'B'] } } as any;

  it('asks a question only when the answers before it call for it', () => {
    expect(whenOf(undefined)).toBeUndefined();
    const when = whenOf({ how: ['A', 'B'], sure: true })!;
    expect(when({ how: 'A', sure: true })).toBe(true);
    expect(when({ how: 'C', sure: true })).toBe(false);
    expect(when({ how: 'A', sure: false })).toBe(false);
  });

  it('speaks the person’s language, and leaves out what has no translation', () => {
    expect(fieldsOf([FIELD], true)[0]).toMatchObject({ label: 'కారణం', hint: undefined });
    expect(fieldsOf([FIELD])[0]).toMatchObject({ label: 'Reason', hint: 'Say why' });
  });

  it('sends a step to its application, and fills in what is known', () => {
    const step = stepAsk('TLC/1', { code: 'REFUSE', label: 'Refuse', tone: 'danger', locked: null, intro: null, fields: [FIELD] });
    expect(step.path).toBe('/cases/TLC%2F1/act/REFUSE');
    expect(step.danger).toBe(true);
    const open = openAsk({ kind: 'CERTIFICATE', name: 'Certificate', nameTe: '', about: '', aboutTe: '', fields: [{ key: 'person', label: 'Your name', kind: 'text' }] }, { person: 'Asha' });
    expect(open.fields[0].value).toBe('Asha');
    expect(open.body!({ person: 'Asha' })).toEqual({ values: { person: 'Asha' } });
  });

  it('keeps what a road was when only its width changes', () => {
    const ask = pieceAsk('TPN-1', { landUses: [], owners: [], wards: [], layers: [] }, { layer: 'ROAD', key: 'R1', name: 'Hunter Road', kind: 'MAIN', widthM: 15 });
    expect(ask.body!({ widthM: 18, use: '', owner: '' })).toMatchObject({ layer: 'ROAD', key: 'R1', kind: 'MAIN', widthM: 18 });
  });
});

describe('Town planning: what an application comes to', () => {
  const FIELDS = fieldsOf([{ key: 'number', label: 'Number', kind: 'text', optional: true }, { key: 'plot', label: 'Plot', kind: 'shape' }, { key: 'how', label: 'How', kind: 'choice' }, { key: 'width', label: 'Width', kind: 'number', when: { how: 'GRID' } }] as any);

  it('works out a price once the land and the sizes are given, not before', () => {
    const ready = previewReady({ preview: ['land', 'width'] }, FIELDS);
    expect(ready({ number: '', plot: [], how: 'GRID', width: '12' })).toBe(false);
    expect(ready({ number: '312', plot: [], how: 'GRID', width: '' })).toBe(false);
    expect(ready({ number: '312', plot: [], how: 'GRID', width: '12' })).toBe(true);
    expect(ready({ number: '', plot: [[79.5, 18], [79.6, 18], [79.6, 18.1]], how: 'FILE', width: '' })).toBe(true);
    expect(askHas(FIELDS, { how: 'GRID', width: '' }, ['width'])).toBe(false);
  });

  it('draws each piece in the colour of its kind, a plot held as security apart', () => {
    const got = previewOf({ rows: [{ label: 'Plots', labelTe: 'ప్లాట్లు', value: '57' }], marked: [{ kind: 'PLOT', geometry: { type: 'Polygon', coordinates: [] } }, { kind: 'ROAD', geometry: null }] } as any, true);
    expect(got.rows[0].label).toBe('ప్లాట్లు');
    expect(got.shapes).toHaveLength(1);
    expect(pieceKey({ kind: 'PLOT', held: true } as any)).toBe('HELD');
    expect(pieceKey({ kind: 'ROAD' } as any)).toBe('ROAD');
  });

  it('asks for a price only for the kinds that have one', () => {
    const form = { kind: 'LAYOUT', name: 'Layout', fields: [] } as any, api = { post: () => of({ rows: [] }) } as any;
    expect(openAsk({ ...form, preview: null }, {}, false, '', api).preview).toBeUndefined();
    expect(openAsk({ ...form, preview: ['land'] }, {}, false, '', api).preview).toBeDefined();
  });
});

describe('Town planning: a list of old plots', () => {
  const HEAD = LRS_COLUMNS.map((c) => c.label).join(','), LINE = 'LRS/9,"312, part",7,"1,200",55/2019,5-3-2019,"\u20b9 4,500",yes,"Rao, K.",9000000001';

  it('reads the file as Excel saves it, commas in quotes and all', () => {
    expect(cellsOf('\uFEFFa,"b ""c"", d"\r\n\r\n1,2\n')).toEqual([['a', 'b "c", d'], ['1', '2']]);
    const { rows, problem } = readLrsList(`${HEAD}\r\n${LINE}\r\n`);
    expect(problem).toBe('');
    expect(rows[0]).toMatchObject({ fromNo: 'LRS/9', number: '312, part', areaSqm: '1200', deedOn: '2019-03-05', value: '4500', openSpace: true, person: 'Rao, K.' });
  });

  it('says what is wrong with a file before anything is sent', () => {
    expect(readLrsList(HEAD).problem).toContain('no lines');
    expect(readLrsList('Name,Plot number\nRao,7').problem).toContain('Survey number');
    expect(readLrsList(`${HEAD}\n${Array(501).fill(LINE).join('\n')}`).problem).toContain('501');
  });
});

describe('Town planning: streets and hoarding sites', () => {
  it('sends a site as a place, new or changed', () => {
    const add = siteAsk(O), change = siteAsk(O, { siteNo: 'THS/1', name: 'Hunter Road', longitude: 79.5, latitude: 18 });
    expect(add.body!({ name: 'A', place: { type: 'Point', coordinates: [79.5, 18] } })).toEqual({ name: 'A', longitude: 79.5, latitude: 18 });
    expect([add.method, change.method, change.path]).toEqual(['post', 'put', '/sites/THS%2F1']);
  });

  it('names a road by its own line, or by one drawn for it', () => {
    const line = { type: 'LineString', coordinates: [[79.5, 18], [79.6, 18]] }, ask = streetAsk({ roads: () => of([{ key: 'R1', name: 'Second Lane', geometry: line }]) } as any);
    let shown: any[] = [];
    ask.fields.find((f) => f.key === 'roadKey')!.load!().subscribe((o: any) => (shown = o));
    expect(shown[0].text).toBe('Second Lane (R1)');
    expect(ask.body!({ how: 'PLAN', roadKey: 'R1', name: 'New' })).toEqual({ name: 'New', roadKey: 'R1', geometry: line });
    expect(ask.body!({ how: 'DRAW', roadKey: 'R1', line: 'drawn' })).toEqual({ roadKey: null, geometry: 'drawn' });
    expect(streetDecideAsk({ name: 'New', streetNo: 'TST-1' }).body!({ approve: 'no' })).toEqual({ approve: false });
  });
});

describe('Town planning: words', () => {
  it('marks an application late only when the office holds it', () => {
    const x = { stateText: 'Checked by the office', stateTextTe: 'పరిశీలన', daysLate: 2, waitsFor: 'OFFICE', state: 'OFFICE' };
    expect(caseTag(x)).toEqual({ tone: 'problem', text: 'Checked by the office, late' });
    expect(caseTag({ ...x, waitsFor: 'PERSON' })).toEqual({ tone: 'info', text: 'Checked by the office' });
    expect(caseTag({ ...x, daysLate: 0, waitsFor: 'NONE', state: 'REFUSED', stateText: 'Refused' }).tone).toBe('problem');
  });

  it('says widths and distances plainly', () => {
    expect(metres(9.144)).toBe('9.1\u00a0m');
    expect(metres(null)).toBe('');
    expect(awayText(434)).toBe('430 m away');
    expect(awayText(2350)).toBe('2.4 km away');
    expect(hoverText({ layer: 'ROAD', name: 'Hunter Road', widthM: 15, plannedWidthM: 24 } as any)).toBe('Hunter Road: 15 m wide, planned 24 m');
    expect(hoverText({ areaNo: 'TPA-1', name: 'Bhadrakali Lake', limitM: 30, approximate: true } as any)).toBe('Bhadrakali Lake: limit of 30 m (approximate)');
  });

  it('puts late work first and leads each line to its list', () => {
    const work = planWork([{ page: 'applications', text: 'To check', count: 3, late: 0, view: 'OFFICE' }, { page: 'applications', text: 'To sign', count: 2, late: 1, view: 'MINE' }] as any);
    expect(work).toHaveLength(1);
    expect(work[0].tasks.map((t) => t.label)).toEqual(['To sign', 'To check']);
    expect(queueLink({ page: 'applications', view: 'MINE', kind: 'LAYOUT' } as any)).toBe('applications?view=MINE&kinds=LAYOUT');
    expect(queueLink({ page: 'visits', view: 'LATE' } as any)).toBe('visits');
  });

  it('sends a map file back as the collection the server reads', () => {
    const file = { type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'A' }, geometry: { type: 'Point', coordinates: [79.5, 18] } }] };
    expect(asCollection(readShapes(JSON.stringify(file)).features)).toEqual(file);
    expect(readShapes('{}').problem).toContain('not a GeoJSON file');
  });

  it('draws a plot’s outline for paper, whatever its size', () => {
    const d = outlineOf({ type: 'Polygon', coordinates: [[[79.5, 18], [79.5001, 18], [79.5001, 18.0001], [79.5, 18.0001], [79.5, 18]]] } as any);
    expect(d.startsWith('M')).toBe(true);
    expect(d.match(/[\d.]+/g)!.map(Number).every((n) => n >= 0 && n <= 100)).toBe(true);
    expect(outlineOf(null)).toBe('');
  });
});

describe('Building permissions: what the city’s plan fills in', () => {
  const A = { zone: { code: 'R', approximate: true }, road: { widthM: 9.1, approximate: false }, place: { approximate: false, areaSqm: 201, isPoint: false, surveyNo: null, parcelNo: 'P9', wardNumber: 14, address: 'Ambedkar Nagar' } } as any;

  it('takes the facts, and is sure only of what was measured', () => {
    expect(factsOfPlace(18, 79.5, A)).toEqual({ lat: 18, lng: 79.5, zone: 'R', roadWidthM: 9.1, plotSqm: 201, surveyNo: 'P9', landNo: 'P9', wardNo: 14, address: 'Ambedkar Nagar', sure: { zone: false, road: true } });
    expect(factsOfPlace(18, 79.5, { ...A, place: { ...A.place, isPoint: true, approximate: true } }).plotSqm).toBeUndefined();
  });

  it('keeps the place when the plan has no answer', () => {
    expect(factsOfPlace(18, 79.5, null)).toEqual({ lat: 18, lng: 79.5, sure: { zone: false, road: false } });
  });
});

describe('Town planning: a removal drive', () => {
  const lines = () => linesOf({ list: [{ caseNo: 'TEN-1', title: 'Stall', person: null, usualCost: 2000 }, { caseNo: 'TEN-2', title: 'Shed', person: 'R', usualCost: 0 }] } as any);

  it('asks what happened at every case, and for a photo', () => {
    expect(Object.keys(reportProblems(lines(), [], ''))).toEqual(['result-0', 'result-1', 'photos']);
    const [a, b] = lines();
    expect(reportProblems([{ ...a, result: 'REMOVED' }, { ...b, result: 'NOT_DONE' }], ['p.jpg'], '')).toEqual({ 'note-1': 'Say why it was not removed' });
  });

  it('asks where goods are kept only when some were taken', () => {
    const [a, b] = lines(), took = [{ ...a, result: 'REMOVED' as const, goods: [{ item: 'Rack', quantity: '0', photoRef: null }] }, { ...b, result: 'OWNER' as const }];
    expect(Object.keys(reportProblems(took, ['p.jpg'], ''))).toEqual(['quantity-0-0', 'kept']);
    took[0].result = 'OWNER' as any;
    expect(reportProblems(took, ['p.jpg'], '')).toEqual({});
  });

  it('sends a cost and goods only for what the city removed, the cost as written', () => {
    const [a, b] = lines(), good = { item: ' Rack ', quantity: '2', photoRef: 'g.jpg' };
    const body = reportBody([{ ...a, result: 'REMOVED', cost: '1500.50', goods: [good] }, { ...b, result: 'OWNER', cost: '900', goods: [good] }], ['p.jpg'], 'Store', '');
    expect(body.results[0]).toEqual({ caseNo: 'TEN-1', result: 'REMOVED', cost: '1500.50', note: null, goods: [{ item: 'Rack', quantity: 2, photoRef: 'g.jpg' }] });
    expect(body.results[1]).toMatchObject({ cost: null, goods: [] });
    expect(body).toMatchObject({ keptAt: 'Store', note: null });
  });

  it('says when a drive is past its day and not reported', () => {
    expect(driveTag({ state: 'PLANNED', late: true }).tone).toBe('problem');
    expect(driveTag({ state: 'PLANNED', late: false }).text).toBe('To come');
  });

  it('offers to dispose of goods once their time is over', () => {
    expect(goodsAsk({ over: true, quantity: 1, item: 'Rack', goodsNo: 'G', keptAt: 'Store', keepUntil: '2026-12-01', due: 0 }).fields[0].value).toBe('DISPOSED');
    expect(goodsAsk({ over: false, quantity: 1, item: 'Rack', goodsNo: 'G', caseNo: 'C', keepUntil: '2026-12-30', due: 200 }).intro).toContain('to be paid');
  });
});

describe('Town planning: roads and development rights', () => {
  it('colours each plot by how far it has come, with the road on top', () => {
    const got = roadMarks({ type: 'Polygon', coordinates: [] } as any, [{ takingNo: 'K1', state: 'GIVEN' }, { takingNo: 'K2', state: 'TOLD' }] as any, 'Lane');
    expect(got.map((g) => g.tint)).toEqual(['--pj-land-green', '--pj-land-commercial', '--pj-problem-ink']);
  });

  it('works out a widening once the road and its width are known', () => {
    const ask = roadWorkAsk(() => of([]), HOOKS.api), ready = ask.preview!.ready;
    expect(ready({ how: 'PLAN', roadKey: 'R1', plannedWidthM: '' })).toBe(false);
    expect(ready({ how: 'PLAN', roadKey: 'R1', plannedWidthM: '18' })).toBe(true);
    expect(ready({ how: 'DRAW', name: 'New lane', plannedWidthM: '9', line: [[79.5, 18]] })).toBe(false);
    expect(ask.body!({ how: 'PLAN', roadKey: 'R1', name: 'x', part: false, line: null, plannedWidthM: '18', widthM: '9', reason: '' })).toEqual({ roadKey: 'R1', name: null, geometry: null, widthM: null, plannedWidthM: '18', reason: null });
  });

  it('uses rights on a building, and the rest of them without asking how much', () => {
    const x = { tdrNo: 'TDR-1', leftSqm: 150 };
    expect(useAsk(x).fields.map((f) => f.key)).toEqual(['appNo', 'sqm']);
    expect(useAsk(x, false, 'BPM-9', 20).body!({})).toEqual({ tdrNo: 'TDR-1', appNo: 'BPM-9' });
    expect(transferAsk(x, true).te).toBe(true);
  });

  it('opens every record on its own page, and sends an objection where it belongs', () => {
    expect(linkOf('road', 'TRW-1')).toBe('road-works/TRW-1');
    expect(linkOf('tdr', 'TDR-1')).toBe('tdrs?search=TDR-1');
    expect(objectAsk({ refType: 'ROAD', planNo: 'TRW-1', name: 'Lane', nameTe: null }).path).toBe('/road-works/TRW-1/object');
    expect(queueLink({ page: 'enforcement', view: 'mine', kind: 'ILLEGAL', text: '', count: 1, late: 0 })).toBe('violations?view=mine&kinds=ILLEGAL');
  });
});

describe('Town planning: report, wards and the open pages', () => {
  it('sends an objection to each kind of notice where the server takes it', () => {
    const at = (refType: 'PLAN' | 'CASE' | 'ROAD') => objectAsk({ refType, planNo: 'N 1', name: 'x', nameTe: null }).path;
    expect([at('PLAN'), at('CASE'), at('ROAD')]).toEqual(['/plans/N%201/objections', '/cases/N%201/object', '/road-works/N%201/object']);
  });

  it('counts in whole steps on a chart that is not about money', () => {
    expect(scaleOf(3, true)).toEqual([0, 1, 2, 3]);
    expect(scaleOf(20, true).every(Number.isInteger)).toBe(true);
    expect(scaleOf(0, true)).toEqual([0, 1]);
  });

  it('says where the open ones are, the late first', () => {
    expect(standText({ steps: [{ code: 'A', text: 'Checked', count: 5, late: 0 }, { code: 'B', text: 'Visit', count: 1, late: 1 }] })).toBe('Visit: 1 (1 late), Checked: 5');
  });

  it('keeps every rupee when small heads are put together', () => {
    const rows = Array.from({ length: 10 }, (_, i) => ({ text: `H${i}`, amount: `${i + 1}.50` })), got = moneyBars(rows);
    expect(got).toHaveLength(8);
    expect(got.reduce((s, r) => s + r.amount, 0)).toBe(60);
    expect(got[0]).toMatchObject({ name: 'H9', share: 100 });
    expect(moneyBars([{ text: 'None', amount: '0.00' }])).toEqual([]);
  });

  it('tells what a ward lacks, of everything or of one kind', () => {
    const a = (code: string, short: number) => ({ code, name: code, have: 0, need: short, short, withinM: 800, reachedPercent: null }), w = { short: 3, amenities: [a('SCHOOL', 2), a('PARK', 1), a('MARKET', 0)] };
    expect(lacksText(w)).toBe('2 schools, 1 park');
    expect(lacksText(w, 'MARKET')).toBe('');
    expect([shortOf(w, ''), shortOf(w, 'PARK')]).toEqual([3, 1]);
    expect([0, 1, 2, 3].map(levelOf)).toEqual([0, 1, 1, 2]);
  });

  it('warns a buyer about each plot the city still holds', () => {
    expect(heldText(['3', '7', '9'])).toContain('Plots 3, 7 and 9 are held');
    expect(heldText(['3'])).toContain('Do not buy it yet');
    expect(heldText(Array.from({ length: 15 }, (_, i) => `${i + 1}`))).toContain('and 3 more');
    expect(heldText([])).not.toContain('Do not');
  });

  it('says on the City Map what was clicked, a pin before the land under it', () => {
    const at = { lat: 17.9, lng: 79.5 }, hits = [
      { geometry: { type: 'Polygon' }, properties: { id: 'tpl-area:PA-1', name: 'Lake', kind: 'Lake or tank', limit: '30 m around it', authority: null, approximate: true } },
      { geometry: { type: 'Polygon' }, properties: { id: 'ward:14' } },
      { geometry: { type: 'Point' }, properties: { id: 'tpl-case:TLP-1', caseNo: 'TLP-1', name: 'Sai Nagar', kind: 'Layout', dueOn: '2026-12-30' } },
      { geometry: { type: 'Point' }, properties: { id: 'tpl-case:TLP-1', caseNo: 'TLP-1', name: 'Sai Nagar', kind: 'Layout' } },
    ];
    const [pin, lake, ...more] = drawnHere(hits, at, false, (d) => `on ${d}`);
    expect(more).toEqual([]);
    expect(pin).toMatchObject({ title: 'Sai Nagar', kind: 'Layout', open: { path: ['/modules/tpl', 'applications', 'TLP-1'] }, facts: [{ label: 'Number', value: 'TLP-1' }, { label: 'Due by', value: 'on 2026-12-30' }] });
    expect(lake).toMatchObject({ approximate: true, facts: [{ label: 'Limit', value: '30 m around it' }], open: { path: ['/modules/tpl', 'check'], query: at } });
    expect(drawnHere(hits, at, true, (d) => d)[1].facts[0].label).toBe('పరిమితి');
  });

  it('opens its public addresses and no others', () => {
    expect(tplPublicPage(url('public/planning'))?.posParams).toEqual({});
    expect(tplPublicPage(url('public/planning/paper/TLC-1'))?.posParams?.['view'].path).toBe('TLC-1');
    expect(tplPublicPage(url('public/licence/1'))).toBeNull();
    expect(TPL_PUBLIC_NAV.every((p) => p.te && p.hintTe)).toBe(true);
    expect(factText({ label: 'Given on', labelTe: '', value: '2026-12-01' })).toBe('1 Dec 2026');
  });
});
