import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { TplGroup, TplOptions, TplPlanChoices } from '../../core/models/tpl.model';
import { dateText, timeText } from '../../shared/format/pj-format';
import { Ask, AskField, RegisterSpec, fact } from '../../shared/register';
import { pointsOfShape } from '../../shared/ui/shape-map.component';
import { TplPaperKind } from './tpl-paper';
import { AREA_GROUP, EFFECT_TEXT, MODE_TEXT, PLAN_TONE, VERDICT, can, caseTag, dayFrom, metres, modeOptions, rupees, sqMetres } from './tpl-utils';

/** What a list can ask its page to do. */
export interface TplHooks {
  pay: (refNo: string) => void;
  paper: (kind: TplPaperKind, no: string) => void;
  go: (key: string) => void;
  /** The kinds of protected area, with their distances. */
  areaKinds: () => TplAreaKind[];
  /** Opens the form that reads a map file. */
  loadFile: () => void;
  /** Opens the form that reads a list of old plots. */
  loadList: () => void;
  /** The roads of the plan, with their lines. */
  roads: () => Observable<Row[]>;
}
export interface TplAreaKind { code: string; name: string; nameTe?: string; group: string; by?: string; effect: string; limitText: string; authority: string; nocName?: string; count: number; limits?: any[] }

type Row = Record<string, any>;
const count = (key: string) => (p: any) => p.counts?.[key];
const ward = (x: Row) => (x['wardNumber'] ? `Ward ${x['wardNumber']}` : '');
const when = (v: string | null) => (v ? dateText(v) : '');
const at = (v: string) => `${dateText(v)}, ${timeText(v)}`;
const ALL = { value: '', text: 'All' };
const options = (pairs: [string, string][]) => pairs.map(([value, text]) => ({ value, text }));
const DAYS = [{ key: 'since', label: 'From', kind: 'date' as const, options: [] }, { key: 'until', label: 'Until', kind: 'date' as const, options: [] }];

export type TplList = 'applications' | 'receipts' | 'changes' | 'plans' | 'objections' | 'areas' | 'rechecks' | 'roads' | 'land' | 'activity' | 'messages' | 'layouts' | 'old-plots' | 'street' | 'doors' | 'handoffs' | 'adverts' | 'sites';

/** Yes or no, with what is said about it. */
export function decide(heading: string, path: string, yes: string, no: string, intro?: string): Ask {
  return {
    heading, intro, path, saveText: 'Save the decision',
    fields: [{ key: 'approve', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: yes }, { value: 'no', text: no }] }, { key: 'note', label: 'Note', kind: 'long', optional: true, hint: 'Say why, if it is refused' }],
    rules: (v) => [[v['approve'] === 'no' && String(v['note'] || '').trim().length < 5, 'note', 'Say why it is refused']],
    body: (v) => ({ ...v, approve: v['approve'] === 'yes' }),
  };
}

export function adjustAsk(kind: 'WRITE_OFF' | 'REFUND', refNo: string, amount?: unknown): Ask {
  return {
    heading: kind === 'REFUND' ? 'Ask for a refund' : 'Ask for a write-off', intro: `On ${refNo}. The Commissioner approves it before anything changes.`, path: '/adjustments', saveText: 'Send to the Commissioner',
    fields: [{ key: 'amount', label: 'Amount (₹)', kind: 'money', min: 1, value: amount ?? '' }, { key: 'reason', label: 'Why', kind: 'long', min: 10 }], body: (v) => ({ ...v, kind, refNo }),
  };
}

export function planAsk(): Ask {
  return {
    heading: 'Start a plan', intro: 'It stays a draft, seen only by the office, until you publish it for objections.', path: '/plans', saveText: 'Save the draft',
    fields: [
      { key: 'name', label: 'Name', kind: 'text', min: 5, hint: 'Such as Master Plan 2041, or Widening of Station Road' }, { key: 'nameTe', label: 'Name in Telugu', kind: 'text', optional: true },
      { key: 'kind', label: 'What it is', kind: 'choice', value: 'CHANGE', options: [{ value: 'CHANGE', text: 'A change to the plan in force' }, { value: 'MASTER', text: 'A new master plan', help: 'It replaces the one before it' }] },
      { key: 'preparedBy', label: 'Prepared by', kind: 'text', optional: true, hint: 'The planning authority or consultant' }, { key: 'source', label: 'Order or letter', kind: 'text', optional: true },
      { key: 'about', label: 'What it changes and why', kind: 'long', optional: true, hint: 'People read this when they are asked for objections' }, { key: 'aboutTe', label: 'The same in Telugu', kind: 'long', optional: true }, { key: 'papers', label: 'Papers', kind: 'files', optional: true },
    ],
  };
}

export const answerAsk = (x: Row): Ask => ({
  heading: `Answer ${x['person']}`, intro: x['text'], path: `/objections/${encodeURIComponent(x['objectionNo'])}/answer`, saveText: 'Send the answer',
  fields: [{ key: 'accept', label: 'The objection is', kind: 'choice', options: [{ value: 'yes', text: 'Accepted', help: 'Change the plan before it is approved' }, { value: 'no', text: 'Not accepted' }] }, { key: 'answer', label: 'Your answer', kind: 'long', min: 5, hint: 'It is sent to the person' }],
  body: (v) => ({ accept: v['accept'] === 'yes', answer: v['answer'] }),
});

/** A protected area, new or changed. What it is measured by depends on its kind. */
export function areaAsk(kinds: TplAreaKind[], x?: Row, points: any[] = []): Ask {
  const by = (v: any) => kinds.find((k) => k.code === v['kind'])?.by, flat = x?.['geometry']?.type;
  const measured = (key: string, label: string, how: string): AskField => ({ key, label, kind: 'number', min: 0, value: x?.[key] ?? '', optional: true, hint: 'The distance to keep depends on it', when: (v) => by(v) === how });
  return {
    heading: x ? `Change ${x['name']}` : 'Add a protected area', path: x ? `/areas/${encodeURIComponent(x['areaNo'])}/change` : '/areas', saveText: x ? 'Save the change' : 'Add it',
    intro: x ? 'The outline before this is kept. Applications still open are checked again.' : 'Applications still open near it are checked again.',
    fields: [
      { key: 'kind', label: 'What it is', kind: 'select', value: x?.['kind'] || '', options: kinds.map((k) => ({ value: k.code, text: `${k.name} (${k.limitText})` })) }, { key: 'name', label: 'Name', kind: 'text', min: 3, value: x?.['name'] || '' }, { key: 'nameTe', label: 'Name in Telugu', kind: 'text', optional: true, value: x?.['nameTe'] || '' },
      measured('sizeHa', 'Size (hectares)', 'SIZE'), measured('widthM', 'Width (metres)', 'WIDTH'), measured('voltageKv', 'Voltage (kV)', 'VOLTAGE'),
      { key: 'grade', label: 'How often it floods', kind: 'select', value: x?.['grade'] || '', options: options([['HIGH', 'Most years'], ['MEDIUM', 'In heavy rain'], ['LOW', 'Rarely']]), when: (v) => by(v) === 'GRADE' },
      { key: 'maxHeightM', label: 'Greatest height allowed (metres)', kind: 'number', min: 1, value: x?.['maxHeightM'] ?? '', optional: true, when: (v) => v['kind'] === 'AIRPORT' },
      { key: 'drawn', label: 'Drawn as', kind: 'choice', value: flat === 'LineString' ? 'line' : flat === 'Point' ? 'point' : 'area', options: options([['area', 'An outline'], ['line', 'A line, such as a drain'], ['point', 'A point']]) },
      { key: 'geometry', label: 'On the map', kind: 'shape', shape: (v) => v['drawn'] || 'area', value: points },
      { key: 'ownLimitM', label: 'A distance of its own (metres)', kind: 'number', min: 0, optional: true, value: x?.['ownLimitM'] ?? '', hint: 'Only when an order fixes one for this place' }, { key: 'orderNo', label: 'Order or notification', kind: 'text', optional: true, value: x?.['orderNo'] || '' },
      { key: 'surveyed', label: 'This outline was measured on the ground', kind: 'tick', optional: true, value: x ? !x['approximate'] : false, hint: 'If not, it is shown as approximate and never refuses anyone by itself' }, { key: 'note', label: 'Note', kind: 'long', optional: true, value: x?.['note'] || '' },
      ...(x ? [{ key: 'reason', label: 'Why it changes', kind: 'long', min: 5 } as AskField] : []),
    ],
    rules: (v) => [[v['ownLimitM'] !== '' && v['ownLimitM'] != null && !String(v['orderNo'] || '').trim(), 'orderNo', 'Give the order that fixes this distance']],
    body: ({ drawn, ...v }) => v,
  };
}

/** A place for hoardings, new or changed. */
export function siteAsk(o: TplOptions, x?: Row): Ask {
  return {
    heading: x ? `Change ${x['name']}` : 'Add a hoarding site', intro: `Sites stand ${o.adverts.apartM} m apart or more, and not where hoardings are kept out.`, path: x ? `/sites/${encodeURIComponent(x['siteNo'])}` : '/sites', method: x ? 'put' : 'post', saveText: x ? 'Save the change' : 'Add it',
    fields: [
      { key: 'name', label: 'Where it is', kind: 'text', min: 3, value: x?.['name'] ?? '', hint: 'Such as Hunter Road, opposite the stadium' },
      { key: 'kind', label: 'Kind', kind: 'select', value: x?.['kind'] ?? '', options: o.adverts.kinds.map((k) => ({ value: k.code, text: k.name })) }, { key: 'zone', label: 'On', kind: 'select', value: x?.['zone'] ?? '', options: o.adverts.zones.map((k) => ({ value: k.code, text: k.name })), hint: 'The yearly fee depends on it' },
      { key: 'maxSqm', label: 'Largest size (sq m)', kind: 'number', min: 1, max: 1000, value: x?.['maxSqm'] ?? '' }, { key: 'place', label: 'The place on the map', kind: 'shape', shape: 'point', value: x ? [[x['longitude'], x['latitude']]] : [] },
      { key: 'isOpen', label: 'People can apply for it', kind: 'tick', optional: true, value: x ? x['isOpen'] : true }, { key: 'note', label: 'Note', kind: 'long', optional: true, value: x?.['note'] ?? '' },
    ],
    body: ({ place, ...v }) => ({ ...v, longitude: place?.coordinates[0], latitude: place?.coordinates[1] }),
  };
}

/** A name for a street, sent to the Council. A road of the plan brings its own line; another is drawn. */
export function streetAsk(h: Pick<TplHooks, 'roads'>): Ask {
  const lines = new Map<string, Row>();
  return {
    heading: 'Propose a street name', intro: 'The Council decides. The map and every module then show the new name.', path: '/streets', saveText: 'Send to the Council',
    fields: [
      { key: 'how', label: 'The street', kind: 'choice', value: 'PLAN', options: options([['PLAN', 'A road of the plan'], ['DRAW', 'One that is not in the plan']]) },
      { key: 'roadKey', label: 'Which road', kind: 'select', when: (v) => v['how'] === 'PLAN', load: () => h.roads().pipe(map((rows) => rows.map((x) => { lines.set(x['key'], x); return { value: x['key'], text: `${x['name'] || 'No name'} (${x['key']})` }; }))) },
      { key: 'line', label: 'Draw it on the map', kind: 'shape', shape: 'line', when: (v) => v['how'] === 'DRAW', hint: 'Start where door numbers should start' },
      { key: 'name', label: 'New name', kind: 'text', min: 3 }, { key: 'nameTe', label: 'New name in Telugu', kind: 'text', optional: true }, { key: 'oldName', label: 'What people call it now', kind: 'text', optional: true },
      { key: 'prefix', label: 'Door numbers begin with', kind: 'text', optional: true, hint: 'Left empty, the city’s own rule is used' }, { key: 'reason', label: 'Why this name', kind: 'long', min: 10 },
    ],
    body: ({ how, line, ...v }) => ({ ...v, roadKey: how === 'PLAN' ? v['roadKey'] : null, geometry: how === 'PLAN' ? lines.get(v['roadKey'])?.['geometry'] : line }),
  };
}

export const streetDecideAsk = (x: Row): Ask => ({
  heading: `${x['name']}: the Council’s decision`, intro: x['reason'], path: `/streets/${encodeURIComponent(x['streetNo'])}/decide`, saveText: 'Save the decision',
  fields: [{ key: 'approve', label: 'The Council', kind: 'choice', options: options([['yes', 'Agreed to the name'], ['no', 'Did not agree']]) }, { key: 'resolutionNo', label: 'Resolution number', kind: 'text', min: 2 }, { key: 'resolutionOn', label: 'Date of the resolution', kind: 'date', max: dayFrom(0), missing: 'It cannot be after today' }, { key: 'note', label: 'Note', kind: 'long', optional: true }],
  body: (v) => ({ ...v, approve: v['approve'] === 'yes' }),
});

export const kindFilter = (o: TplOptions, group?: TplGroup) => ({ key: 'kinds', label: 'Kind', options: o.kinds.filter((k) => !group || k.group === group).map((k) => ({ value: k.kind, text: k.name })) });

type Make = (o: TplOptions, h: TplHooks) => RegisterSpec<Row>;

const LISTS: Record<TplList, Make> = {
  applications: (o, h) => ({
    path: '/cases', label: 'Applications', one: 'application', many: 'applications', placeholder: 'Number, name, mobile, survey or property number', icon: 'ri-file-list-3-line', emptyHeading: 'No applications here', emptyText: 'Applications appear here as people send them, online or at the office.',
    groupKey: 'view', groups: options([['mine', 'Waiting for me'], ['late', 'Late'], ['open', 'All open'], ['person', 'With applicant'], ['done', 'Finished'], ['all', 'All']]).map((g) => ({ ...g, count: count(g.value) })), filters: [kindFilter(o)],
    id: (x) => x['caseNo'], title: (x) => x['title'], tag: (x) => caseTag(x as any),
    columns: [{ head: 'Application', text: (x) => x['title'], noteHead: 'Number', note: (x) => `${x['caseNo']}, ${x['kindText']}` }, { head: 'Applicant', text: (x) => x['person'] || x['firm'] || '', noteHead: 'Ward', note: ward, from: 'md' },
      { head: 'Plan check', text: (x) => (x['verdict'] ? VERDICT[x['verdict'] as 'YES'].short : ''), from: 'lg' }, { head: 'To decide by', text: (x) => (x['closedOn'] ? '' : when(x['dueOn'])), noteHead: 'Late', note: (x) => (x['daysLate'] > 0 && x['waitsFor'] !== 'PERSON' ? `${x['daysLate']} ${x['daysLate'] === 1 ? 'day' : 'days'} late` : ''), from: 'md' }],
    opens: (x) => h.go(`applications/${x['caseNo']}`), facts: () => [], exports: true, add: can(o, 'cases.open') ? [{ text: 'Take an application', run: () => h.go('new') }] : [],
  }),

  'old-plots': (o, h) => ({
    ...LISTS.applications(o, h), query: { kinds: 'LRS' }, filters: [], label: 'Old plots', many: 'old plots', one: 'old plot', icon: 'ri-file-edit-line', emptyHeading: 'No old plots here', emptyText: 'People apply for these themselves, or the state’s portal and the sub-registrar send a list.',
    add: can(o, 'cases.open') ? [{ text: 'Load a list', run: () => h.loadList() }, { text: 'Take an application', run: () => h.go('new') }] : [],
  }),

  adverts: (o, h) => ({
    ...LISTS.applications(o, h), query: { group: 'ADVERTS' }, filters: [kindFilter(o, 'ADVERTS')], label: 'Hoardings and towers', many: 'permissions', one: 'permission', icon: 'ri-advertisement-line', emptyHeading: 'Nothing here', emptyText: 'Requests for hoardings, banners, towers and cables appear here.',
  }),

  layouts: (_o, h) => ({
    path: '/layouts', label: 'Approved layouts', one: 'layout', many: 'layouts', placeholder: 'Name, number, survey number or developer', icon: 'ri-layout-grid-line', emptyHeading: 'No approved layouts yet', emptyText: 'A layout appears here once its draft approval is given.', exports: true,
    groups: [{ ...ALL, count: count('all') }, ...options([['WORKS', 'Works going on'], ['FINAL', 'Works done'], ['DONE', 'Finally approved']]).map((g) => ({ ...g, count: count(g.value) }))],
    id: (x) => x['caseNo'], title: (x) => x['name'], tag: (x) => ({ tone: x['state'] === 'DONE' ? 'done' : 'pending', text: x['stateText'] }), opens: (x) => h.go(`applications/${x['caseNo']}`), facts: () => [],
    columns: [{ head: 'Layout', text: (x) => x['name'], noteHead: 'Approval', note: (x) => x['documentNo'] || x['caseNo'] }, { head: 'By', text: (x) => x['by'] || '', noteHead: 'Ward', note: ward, from: 'md' }, { head: 'Land', text: (x) => sqMetres(x['areaSqm']), noteHead: 'Open space', note: (x) => `${sqMetres(x['openSpaceSqm'])} open`, num: true, from: 'lg' },
      { head: 'Plots', text: (x) => String(x['plots']), num: true }, { head: 'Held as security', text: (x) => (x['held'].length ? String(x['held'].length) : 'None'), noteHead: 'Which', note: (x) => x['held'].slice(0, 6).join(', ') + (x['held'].length > 6 ? ' and more' : ''), from: 'md' }],
  }),

  street: (o, h) => ({
    path: '/streets', label: 'Street names', one: 'street', many: 'streets', placeholder: 'Name, old name or resolution', icon: 'ri-signpost-line', emptyHeading: 'No streets here', emptyText: 'Propose a name; the Council decides on it, and then its doors can be numbered.', exports: true, detail: (x) => `/streets/${encodeURIComponent(x['streetNo'])}`,
    groups: [{ ...ALL, count: count('all') }, ...options([['PROPOSED', 'For the Council'], ['NAMED', 'Named'], ['REFUSED', 'Not agreed']]).map((g) => ({ ...g, count: count(g.value) }))],
    id: (x) => x['streetNo'], title: (x) => x['name'], tag: (x) => ({ tone: ({ PROPOSED: 'pending', NAMED: 'done', REFUSED: 'neutral' } as const)[x['state'] as 'NAMED'], text: x['stateText'] }),
    columns: [{ head: 'Street', text: (x) => x['name'], noteHead: 'Before', note: (x) => (x['oldName'] ? `was ${x['oldName']}` : '') }, { head: 'Ward', text: ward, noteHead: 'Length', note: (x) => metres(x['lengthM']), from: 'md' }, { head: 'Doors numbered', text: (x) => String(x['doors']), num: true }, { head: 'Resolution', text: (x) => x['resolutionNo'] || '', noteHead: 'Of', note: (x) => when(x['resolutionOn']), from: 'lg' }],
    facts: (x) => [...fact('In Telugu', x['nameTe']), ...fact('Name before', x['oldName']), ...fact('Ward', x['wardNumber']), ...fact('Length', metres(x['lengthM'])), ...fact('Why', x['reason']), ...fact('Door numbers begin with', x['prefix']), ...fact('Council resolution', x['resolutionNo'] ? `${x['resolutionNo']}, ${when(x['resolutionOn'])}` : '')],
    actions: (x) => [
      ...(x['state'] === 'PROPOSED' && can(o, 'streets.approve') ? [{ text: 'Record the Council’s decision', ask: () => streetDecideAsk(x) }] : []),
      ...(x['toNumber']?.length && can(o, 'streets.manage') ? [{ text: `Number ${x['toNumber'].length} ${x['toNumber'].length === 1 ? 'door' : 'doors'}`, ask: (): Ask => ({ heading: `Number the doors on ${x['name']}`, intro: `${x['toNumber'].length === 1 ? 'One property gets its number' : `${x['toNumber'].length} properties get the numbers shown beside them`}, and Property Tax takes them. Each keeps its old number on record.`, path: `/streets/${encodeURIComponent(x['streetNo'])}/number`, saveText: 'Give the numbers', fields: [] }) }] : []),
    ],
    add: can(o, 'streets.manage') ? [{ text: 'Propose a name', ask: () => streetAsk(h) }] : [],
  }),

  doors: () => ({
    path: '/doors', label: 'Door numbers', one: 'door', many: 'doors', placeholder: 'New number, old number, property or street', icon: 'ri-home-7-line', emptyHeading: 'No doors numbered yet', emptyText: 'Doors are numbered from the page of a named street.', exports: true,
    id: (x) => x['doorNo'], title: (x) => `Door ${x['doorNo']}`, stateHead: 'Unit number', tag: (x) => (x['unitCode'] ? { tone: 'done', text: x['unitCode'] } : { tone: 'neutral', text: 'None' }),
    columns: [{ head: 'Door', text: (x) => x['doorNo'], noteHead: 'Before', note: (x) => (x['oldDoorNo'] ? `was ${x['oldDoorNo']}` : '') }, { head: 'Street', text: (x) => x['street'], noteHead: 'Ward', note: ward }, { head: 'Property', text: (x) => x['upin'], from: 'md' }, { head: 'Given on', text: (x) => when(x['givenAt']), from: 'lg' }],
    facts: (x) => [...fact('Street', x['street']), ...fact('Number before', x['oldDoorNo']), ...fact('Property', x['upin'], true), ...fact('Unit number', x['unitCode'], true), ...fact('Given on', when(x['givenAt']))],
  }),

  handoffs: (o, h) => ({
    path: '/handoffs', label: 'Sent to other modules', one: 'record', many: 'records', placeholder: 'Number, name or what was done', icon: 'ri-share-forward-line', emptyHeading: 'Nothing sent yet', emptyText: 'New plots, joined plots, towers and open spaces go to the module that looks after them, and are listed here.', exports: true,
    groups: [{ ...ALL, count: count('all') }, ...options([['SENT', 'To be taken'], ['DONE', 'Taken'], ['WAITING', 'Waiting for the module']]).map((g) => ({ ...g, count: count(g.value) }))],
    id: (x) => x['id'], title: (x) => `${x['kindText']}, ${x['title']}`, tag: (x) => ({ tone: ({ SENT: 'problem', DONE: 'done', WAITING: 'neutral' } as const)[x['state'] as 'DONE'], text: x['stateText'] }),
    columns: [{ head: 'What', text: (x) => x['title'], noteHead: 'Kind', note: (x) => x['kindText'] }, { head: 'To', text: (x) => x['moduleName'] }, { head: 'What came of it', text: (x) => x['result'] || '', from: 'md' }, { head: 'Sent', text: (x) => when(x['createdAt']), from: 'lg' }],
    facts: (x) => [...fact('To', x['moduleName']), ...fact('About', x['refNo'], true), ...fact('Ward', x['wardNumber']), ...fact('What came of it', x['result']), ...fact('Sent', at(x['createdAt'])), ...fact('Taken', x['doneAt'] ? at(x['doneAt']) : '')],
    actions: (x) => [...(x['state'] === 'SENT' && can(o, 'cases.work') ? [{ text: 'Send it again', ask: (): Ask => ({ heading: `Send it to ${x['moduleName']} again`, intro: x['result'] || undefined, path: `/handoffs/${x['id']}/again`, saveText: 'Send it again', fields: [] }) }] : []), ...(x['caseNo'] ? [{ text: 'Open the application', run: () => h.go(`applications/${x['caseNo']}`) }] : [])],
  }),

  sites: (o, h) => ({
    path: '/sites', label: 'Hoarding sites', one: 'site', many: 'sites', placeholder: 'Number, place or note', icon: 'ri-map-pin-2-line', emptyHeading: 'No sites here', emptyText: 'Add the city’s own places for hoardings; people then choose a free one when they apply.', exports: true,
    groups: [{ ...ALL, count: count('all') }, ...options([['FREE', 'Free'], ['ASKED', 'Asked for'], ['TAKEN', 'Taken'], ['CLOSED', 'Not offered']]).map((g) => ({ ...g, count: count(g.value) }))],
    id: (x) => x['siteNo'], title: (x) => x['name'], tag: (x) => ({ tone: ({ FREE: 'done', ASKED: 'pending', TAKEN: 'info', CLOSED: 'neutral' } as const)[x['state'] as 'FREE'], text: x['stateText'] }),
    columns: [{ head: 'Site', text: (x) => x['name'], noteHead: 'Number', note: (x) => x['siteNo'] }, { head: 'Kind', text: (x) => x['kindText'], noteHead: 'On', note: (x) => x['zoneText'], from: 'md' }, { head: 'Ward', text: ward, from: 'lg' }, { head: 'Largest size', text: (x) => sqMetres(x['maxSqm']), num: true, from: 'md' }, { head: 'Fee for a year', text: (x) => rupees(x['yearly']), num: true }, { head: 'Taken until', text: (x) => when(x['until']), from: 'lg' }],
    facts: (x) => [...fact('Number', x['siteNo'], true), ...fact('Kind', x['kindText']), ...fact('On', x['zoneText']), ...fact('Ward', x['wardNumber']), ...fact('Largest size', sqMetres(x['maxSqm'])), ...fact('Fee for a year', rupees(x['yearly'])), ...fact('Held by', x['caseNo'], true), ...fact('Until', when(x['until'])), ...fact('Note', x['note'])],
    actions: (x) => [...(x['caseNo'] ? [{ text: 'Open the application', run: () => h.go(`applications/${x['caseNo']}`) }] : []), ...(can(o, 'sites.manage') ? [{ text: 'Change it', ask: () => siteAsk(o, x) }] : [])],
    add: can(o, 'sites.manage') ? [{ text: 'Add a site', ask: () => siteAsk(o) }] : [],
  }),

  receipts: (o, h) => ({
    path: '/receipts', label: 'Receipts', one: 'receipt', many: 'receipts', placeholder: 'Receipt, application or name', icon: 'ri-bill-line', emptyHeading: 'No receipts yet', emptyText: 'Receipts appear here as money is taken.', exports: true,
    id: (x) => x['receiptNo'], title: (x) => x['receiptNo'], tag: (x) => ({ tone: x['status'] === 'VALID' ? 'done' : 'problem', text: x['status'] === 'VALID' ? 'Paid' : 'Undone' }),
    columns: [{ head: 'Receipt', text: (x) => x['receiptNo'], noteHead: 'Day', note: (x) => when(x['receiptDate']) }, { head: 'From', text: (x) => x['payerName'] || '', noteHead: 'Application', note: (x) => x['refNo'] }, { head: 'Way', text: (x) => MODE_TEXT[x['paymentMode']] || x['paymentMode'], from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    filters: [{ key: 'mode', label: 'Way of paying', options: modeOptions(['CASH', 'UPI', 'CARD', 'CHEQUE', 'DD', 'ONLINE']) }, { key: 'status', label: 'State', options: options([['VALID', 'Paid'], ['BOUNCED', 'Returned by the bank'], ['CANCELLED', 'Cancelled']]) }],
    facts: (x) => [...fact('Amount', rupees(x['amount'])), ...fact('Application', x['refNo'], true), ...fact('From', x['payerName']), ...fact('Way of paying', MODE_TEXT[x['paymentMode']]), ...fact('Reference', x['instrumentNo'] || x['gatewayTxnId'], true), ...fact('Taken by', x['collectedBy']), ...fact('Day', when(x['receiptDate'])), ...fact('Undone because', x['statusReason'])],
    actions: (x) => [
      { text: 'See the receipt', run: () => h.paper('receipt', x['receiptNo']) }, { text: 'Open the application', run: () => h.go(`applications/${x['refNo']}`) },
      ...(x['status'] === 'VALID' && ['CHEQUE', 'DD'].includes(x['paymentMode']) && can(o, 'payment.return') ? [{ text: 'The bank returned it', danger: true, ask: (): Ask => ({ heading: `Cheque for ${x['receiptNo']} returned`, intro: 'The receipt is undone, the amount is owed again and the charge for a returned cheque is added.', path: `/receipts/${encodeURIComponent(x['receiptNo'])}/returned`, danger: true, saveText: 'Undo the receipt', fields: [{ key: 'reason', label: 'What the bank said', kind: 'long', min: 5 }] }) }] : []),
      ...(x['status'] === 'VALID' && can(o, 'adjust.ask') ? [{ text: 'Ask to cancel it', ask: (): Ask => ({ heading: `Cancel receipt ${x['receiptNo']}`, intro: 'The Commissioner approves it first.', path: '/adjustments', saveText: 'Send to the Commissioner', fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 10 }], body: (v) => ({ ...v, kind: 'CANCEL', receiptNo: x['receiptNo'], refNo: x['refNo'], amount: x['amount'] }) }) }] : []),
    ],
  }),

  changes: (o, h) => ({
    path: '/adjustments', label: 'Changes to dues', one: 'request', many: 'requests', placeholder: 'Request, application or receipt', icon: 'ri-exchange-funds-line', emptyHeading: 'None here', emptyText: 'Write-offs and refunds are asked for from an application, and cancelled receipts from the receipt.',
    groups: [{ value: 'ASKED', text: 'To decide', count: count('ASKED') }, { value: 'APPROVED', text: 'Approved', count: count('APPROVED') }, { value: 'REFUSED', text: 'Refused', count: count('REFUSED') }, ALL], filters: [{ key: 'kind', label: 'Kind', options: options([['WRITE_OFF', 'Write-off'], ['REFUND', 'Refund'], ['CANCEL', 'Cancelled receipt']]) }],
    id: (x) => x['adjustmentNo'], title: (x) => `${x['kindText']}, ${x['adjustmentNo']}`, tag: (x) => ({ tone: ({ ASKED: 'pending', APPROVED: 'done', REFUSED: 'problem' } as const)[x['state'] as 'ASKED'], text: { ASKED: 'To decide', APPROVED: 'Approved', REFUSED: 'Refused' }[x['state'] as string] || x['state'] }),
    columns: [{ head: 'Request', text: (x) => x['kindText'], noteHead: 'Number', note: (x) => x['adjustmentNo'] }, { head: 'On', text: (x) => x['refNo'] }, { head: 'Why', text: (x) => x['reason'], from: 'lg' }, { head: 'Asked by', text: (x) => x['askedBy'], noteHead: 'Asked on', note: (x) => when(x['askedAt']), from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('Amount', rupees(x['amount'])), ...fact('On', x['refNo'], true), ...fact('Receipt', x['receiptNo'], true), ...fact('Why', x['reason']), ...fact('Asked by', `${x['askedBy']}, ${when(x['askedAt'])}`), ...fact('Decided by', x['decidedBy'] ? `${x['decidedBy']}, ${when(x['decidedAt'])}` : ''), ...fact('Note', x['decisionNote'])],
    actions: (x) => [...(x['state'] === 'ASKED' && can(o, 'adjust.approve') ? [{ text: 'Decide', ask: () => decide(`${x['kindText']} of ${rupees(x['amount'])}`, `/adjustments/${x['adjustmentNo']}/decide`, 'Approve it', 'Refuse it', x['reason']) }] : []), { text: 'Open the application', run: () => h.go(`applications/${x['refNo']}`) }],
  }),

  plans: (o, h) => ({
    path: '/plans', label: 'Plans', one: 'plan', many: 'plans', placeholder: 'Name or number', icon: 'ri-map-2-line', emptyHeading: 'No plans yet', emptyText: 'Start a draft, then draw what it changes or load the planning authority’s file.',
    groups: [ALL, ...options([['IN_FORCE', 'In force'], ['OBJECTIONS', 'Open for objections'], ['DRAFT', 'Drafts'], ['APPROVED', 'Approved'], ['REPLACED', 'Replaced']])],
    id: (x) => x['planNo'], title: (x) => x['name'], tag: (x) => ({ tone: PLAN_TONE[x['state']] || 'neutral', text: x['stateText'] }), opens: (x) => h.go(`plans/${x['planNo']}`), facts: () => [],
    columns: [{ head: 'Plan', text: (x) => x['name'], noteHead: 'Number', note: (x) => x['planNo'] }, { head: 'Kind', text: (x) => (x['kind'] === 'MASTER' ? 'Master plan' : 'Change to the plan'), from: 'md' }, { head: 'In force from', text: (x) => when(x['effectiveFrom']), noteHead: 'Objections until', note: (x) => (x['openNow'] ? `Objections until ${when(x['objectionsUntil'])}` : '') }, { head: 'Objections', text: (x) => (x['objections'].all ? `${x['objections'].all}${x['objections'].open ? `, ${x['objections'].open} to answer` : ''}` : ''), from: 'md' }],
    add: can(o, 'plans.manage') ? [{ text: 'Start a plan', ask: planAsk }] : [],
  }),

  objections: (o, h) => ({
    path: '/objections', label: 'Objections', one: 'objection', many: 'objections', placeholder: 'Name, words or number', icon: 'ri-discuss-line', emptyHeading: 'No objections here', emptyText: 'What people say about a draft plan or a public notice appears here.', exports: true,
    groups: [{ value: 'OPEN', text: 'To answer' }, { value: 'ACCEPTED', text: 'Accepted' }, { value: 'REJECTED', text: 'Not accepted' }, ALL],
    id: (x) => x['objectionNo'], title: (x) => `${x['person']}, ${x['objectionNo']}`, tag: (x) => ({ tone: ({ OPEN: 'pending', ACCEPTED: 'done', REJECTED: 'neutral' } as const)[x['state'] as 'OPEN'], text: { OPEN: 'To answer', ACCEPTED: 'Accepted', REJECTED: 'Not accepted' }[x['state'] as string] || '' }),
    columns: [{ head: 'From', text: (x) => x['person'], noteHead: 'Number', note: (x) => x['objectionNo'] }, { head: 'What it says', text: (x) => x['text'] }, { head: 'About', text: (x) => x['refNo'], noteHead: 'Received', note: (x) => when(x['createdAt']), from: 'md' }],
    facts: (x) => [...fact('What it says', x['text']), ...fact('About', x['refNo'], true), ...fact('Mobile', x['mobile']), ...fact('Received', when(x['createdAt'])), ...fact('Answer', x['answer']), ...fact('Answered by', x['answeredBy'] ? `${x['answeredBy']}, ${when(x['answeredAt'])}` : '')],
    actions: (x) => [...(x['state'] === 'OPEN' && can(o, 'plans.manage') ? [{ text: 'Answer it', ask: () => answerAsk(x) }] : []), { text: x['refType'] === 'PLAN' ? 'Open the plan' : 'Open the application', run: () => h.go(`${x['refType'] === 'PLAN' ? 'plans' : 'applications'}/${x['refNo']}`) }],
  }),

  areas: (o, h) => ({
    path: '/areas', label: 'Protected areas', one: 'area', many: 'areas', placeholder: 'Name, kind or order', icon: 'ri-shield-check-line', emptyHeading: 'No areas here', emptyText: 'Add lakes, drains, monuments and lines, or load them from a file.', detail: (x) => `/areas/${encodeURIComponent(x['areaNo'])}`, exports: true,
    groupKey: 'group', groups: [ALL, ...options(Object.entries(AREA_GROUP))], filters: [{ key: 'kind', label: 'Kind', options: h.areaKinds().map((k) => ({ value: k.code, text: k.name })) }],
    id: (x) => x['areaNo'], title: (x) => x['name'], stateHead: 'Outline', tag: (x) => (x['approximate'] ? { tone: 'pending', text: 'Approximate' } : { tone: 'done', text: 'Measured' }),
    columns: [{ head: 'Area', text: (x) => x['name'], noteHead: 'Kind', note: (x) => x['kindName'] }, { head: 'Distance to keep', text: (x) => (x['limitM'] ? metres(x['limitM']) : 'The area itself'), noteHead: 'Then', note: (x) => (x['beyondM'] ? `Permission up to ${metres(x['beyondM'] + x['limitM'])}` : '') }, { head: 'What it means', text: (x) => EFFECT_TEXT[x['effect']] || '', from: 'md' }, { head: 'Who decides', text: (x) => x['authority'] || '', from: 'lg' }],
    facts: (x) => [...fact('Kind', x['kindName']), ...fact('Distance to keep', x['limitM'] ? metres(x['limitM']) : 'The area itself'), ...fact('What it means', EFFECT_TEXT[x['effect']]), ...fact('Permission', x['nocName']), ...fact('Who decides', x['authority']), ...fact('Size', x['sizeHa'] ? `${x['sizeHa']} hectares` : ''), ...fact('Width', metres(x['widthM'])), ...fact('Voltage', x['voltageKv'] ? `${x['voltageKv']} kV` : ''), ...fact('Greatest height', metres(x['maxHeightM'])),
      ...fact('Rule or order', x['source']), ...fact('On the map since', when(x['validFrom'])), ...fact('Note', x['note'])],
    actions: (x) => (can(o, 'areas.manage') ? [
      { text: 'Change it', ask: () => areaAsk(h.areaKinds(), x, pointsOfShape(x['geometry'])) },
      { text: 'Take it off the map', danger: true, ask: (): Ask => ({ heading: `Take off ${x['name']}`, intro: 'It stays in the record with today as its last day. Applications still open near it are checked again.', path: `/areas/${encodeURIComponent(x['areaNo'])}/end`, danger: true, saveText: 'Take it off', fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] }) },
    ] : []),
    add: can(o, 'areas.manage') ? [{ text: 'Add an area', ask: () => areaAsk(h.areaKinds()) }, { text: 'Load a map file', run: () => h.loadFile() }] : [],
  }),

  rechecks: (_o, h) => ({
    path: '/rechecks', label: 'Changed answers', one: 'application', many: 'applications', placeholder: 'Number, name or what changed', icon: 'ri-refresh-line', emptyHeading: 'Nothing has changed', emptyText: 'When a rule or a protected area changes, open applications with a new answer appear here.',
    groups: [{ value: 'OPEN', text: 'To look at' }, { value: 'SEEN', text: 'Dealt with' }, ALL],
    id: (x) => x['id'], title: (x) => `${x['title']}, ${x['refNo']}`, tag: (x) => (x['state'] === 'OPEN' ? { tone: 'pending', text: 'To look at' } : { tone: 'done', text: 'Dealt with' }),
    columns: [{ head: 'Application', text: (x) => x['title'], noteHead: 'Number', note: (x) => x['refNo'] }, { head: 'What is different', text: (x) => x['change'] }, { head: 'Because', text: (x) => x['why'], from: 'md' }, { head: 'When', text: (x) => when(x['createdAt']), from: 'lg' }],
    facts: (x) => [...fact('What is different', x['change']), ...fact('Because', x['why']), ...fact('Ward', x['wardNumber']), ...fact('When', at(x['createdAt'])), ...fact('Dealt with by', x['seenBy'] ? `${x['seenBy']}, ${when(x['seenAt'])}` : '')],
    actions: (x) => [...(x['module'] === 'TPL' ? [{ text: 'Open the application', run: () => h.go(`applications/${x['refNo']}`) }] : []),
      ...(x['state'] === 'OPEN' ? [{ text: 'Mark it dealt with', ask: (): Ask => ({ heading: `Dealt with ${x['refNo']}`, intro: 'Do this once you have looked at the application with its new answer.', path: `/rechecks/${x['id']}/seen`, saveText: 'Mark it', fields: [] }) }] : [])],
  }),

  roads: () => ({
    path: '/plan-pieces', query: { layer: 'ROAD' }, label: 'Roads', one: 'road', many: 'roads', placeholder: 'Name of the road', icon: 'ri-road-map-line', emptyHeading: 'No roads here', emptyText: 'Roads come with the master plan.', exports: true, groupKey: 'planned', groups: [ALL, { value: 'true', text: 'To be widened' }],
    id: (x) => x['id'], title: (x) => x['name'] || x['key'], stateHead: 'Width', tag: (x) => (x['approximate'] ? { tone: 'pending', text: 'Approximate' } : { tone: 'done', text: 'Measured' }),
    columns: [{ head: 'Road', text: (x) => x['name'] || 'No name', noteHead: 'Number', note: (x) => x['key'] }, { head: 'Wide today', text: (x) => metres(x['widthM']), num: true }, { head: 'In the plan', text: (x) => (x['plannedWidthM'] > (x['widthM'] || 0) ? metres(x['plannedWidthM']) : 'No change'), num: true }, { head: 'Plan', text: (x) => x['planName'], from: 'md' }],
    facts: (x) => [...fact('Wide today', metres(x['widthM'])), ...fact('In the plan', metres(x['plannedWidthM'])), ...fact('Kind', x['kindName']), ...fact('Plan', x['planName']), ...fact('Since', when(x['since']))],
  }),

  land: () => ({
    path: '/plan-pieces', query: { layer: 'SURVEY' }, label: 'Survey numbers', one: 'survey number', many: 'survey numbers', placeholder: 'Survey number', icon: 'ri-landscape-line', emptyHeading: 'No survey numbers yet', emptyText: 'Load the land records file into a draft plan.', exports: true,
    id: (x) => x['id'], title: (x) => `Survey number ${x['key']}`, stateHead: 'Outline', tag: (x) => (x['approximate'] ? { tone: 'pending', text: 'Approximate' } : { tone: 'done', text: 'Measured' }),
    columns: [{ head: 'Number', text: (x) => x['key'], noteHead: 'Name', note: (x) => x['name'] || '' }, { head: 'Whose land', text: (x) => x['kindName'] }, { head: 'From', text: (x) => x['planName'], from: 'md' }],
    facts: (x) => [...fact('Whose land', x['kindName']), ...fact('From', x['planName']), ...fact('Since', when(x['since'])), ...fact('Size', sqMetres(x['areaSqm']))],
  }),

  activity: (_o, h) => ({
    path: '/activity', label: 'Activity in Town Planning', one: 'entry', many: 'entries', placeholder: 'Number, person or what was done', icon: 'ri-history-line', emptyHeading: 'Nothing done yet', emptyText: 'Every step taken in Town Planning is written down here.', groupKey: 'area', exports: true,
    groups: [ALL, ...options([['CASES', 'Applications'], ['PLANS', 'Plans'], ['RULES', 'Rules and areas'], ['ROADS', 'Roads and rights'], ['MONEY', 'Money'], ['SETUP', 'Settings']])], filters: DAYS,
    id: (x) => x['id'], title: (x) => x['text'], tag: (x) => ({ tone: 'neutral', text: x['areaText'] }), stateHead: 'Part',
    columns: [{ head: 'What was done', text: (x) => x['text'], noteHead: 'Number', note: (x) => x['no'] || '' }, { head: 'By', text: (x) => x['actor'] }, { head: 'When', text: (x) => at(x['at']), from: 'md' }],
    facts: (x) => [...fact('By', x['actor']), ...fact('When', at(x['at'])), ...fact('Number', x['no'], true), ...fact('From the computer at', x['address'])],
    actions: (x) => (x['no'] && x['page'] ? [{ text: 'Open the record', run: () => h.go(x['page'] === 'case' || x['page'] === 'plan' ? `${x['page'] === 'case' ? 'applications' : 'plans'}/${x['no']}` : `${x['page']}?search=${encodeURIComponent(x['no'])}`) }] : []),
  }),

  messages: (_o, h) => ({
    path: '/messages', label: 'Messages sent', one: 'message', many: 'messages', placeholder: 'Mobile, words or number', icon: 'ri-message-2-line', emptyHeading: 'No messages yet', emptyText: 'What applicants are told at each step appears here.', exports: true,
    groups: [ALL, { value: 'KEPT', text: 'To a mobile', count: count('KEPT') }, { value: 'NO_NUMBER', text: 'No mobile number', count: count('NO_NUMBER') }], filters: DAYS,
    id: (x) => x['id'], title: (x) => x['kindText'], tag: (x) => (x['state'] === 'NO_NUMBER' ? { tone: 'pending', text: 'No mobile number' } : { tone: 'neutral', text: 'Kept here' }),
    columns: [{ head: 'To', text: (x) => x['to'] || 'Nobody', note: (x) => x['kindText'], noteHead: 'About' }, { head: 'What it said', text: (x) => x['text'] }, { head: 'When', text: (x) => at(x['at']), from: 'md' }],
    facts: (x) => [...fact('To', x['to']), ...fact('About', x['no'], true), ...fact('When', at(x['at'])), ...fact('In English', x['text']), ...fact('In Telugu', x['textTe'])],
    actions: (x) => (x['no'] && x['page'] === 'case' ? [{ text: 'Open the application', run: () => h.go(`applications/${x['no']}`) }] : []),
  }),
};

export const TPL_LISTS = new Set<string>(Object.keys(LISTS));
export const tplSpec = (kind: TplList, o: TplOptions, h: TplHooks): RegisterSpec<Row> => LISTS[kind](o, h);

/** A piece drawn into a draft: new, or a change to one that stands today. */
export function pieceAsk(planNo: string, c: TplPlanChoices, was?: Row, points: any[] = []): Ask {
  const is = (l: string) => (v: any) => (was ? was['layer'] === l : v['layer'] === l) && !v['takesAway'];
  return {
    heading: was ? `Change ${was['name'] || was['kindName'] || was['key']}` : 'Draw a change', intro: was ? 'What stands today is kept in the record until this plan comes into force.' : undefined, path: `/plans/${encodeURIComponent(planNo)}/pieces`, saveText: 'Add it to the draft',
    fields: [
      ...(was ? [{ key: 'takesAway', label: 'Take it out of the plan', kind: 'tick', optional: true } as AskField] : [{ key: 'layer', label: 'What it is', kind: 'choice', value: 'LANDUSE', options: options([['LANDUSE', 'A land use'], ['ROAD', 'A road'], ['SURVEY', 'A survey number']]) } as AskField]),
      { key: 'key', label: 'Survey number', kind: 'text', min: 1, when: (v) => !was && v['layer'] === 'SURVEY' },
      { key: 'use', label: 'Land use', kind: 'select', value: was?.['kind'] || '', options: c.landUses.map((u) => ({ value: u.code, text: u.name })), when: is('LANDUSE') }, { key: 'owner', label: 'Whose land it is on record', kind: 'select', value: was?.['kind'] || '', options: c.owners.map((u) => ({ value: u.code, text: u.name })), when: is('SURVEY') },
      { key: 'name', label: 'Name', kind: 'text', optional: true, value: was?.['name'] || '', when: (v) => !v['takesAway'] }, { key: 'widthM', label: 'Wide today (metres)', kind: 'number', min: 1, max: 200, value: was?.['widthM'] ?? '', when: is('ROAD') }, { key: 'plannedWidthM', label: 'Wide in the plan (metres)', kind: 'number', min: 1, max: 200, optional: true, value: was?.['plannedWidthM'] ?? '', when: is('ROAD') },
      { key: 'geometry', label: was ? 'Its shape' : 'On the map', kind: 'shape', value: points, shape: (v) => ((was?.['layer'] || v['layer']) === 'ROAD' ? 'line' : 'area'), when: (v) => !v['takesAway'] },
      { key: 'surveyed', label: 'Measured on the ground', kind: 'tick', optional: true, value: was ? !was['approximate'] : false, when: (v) => !v['takesAway'] }, { key: 'note', label: 'Note', kind: 'text', optional: true },
    ],
    body: ({ use, owner, ...v }) => ({ ...v, layer: was?.['layer'] || v['layer'], key: was?.['key'] || v['key'] || null, kind: (was?.['layer'] || v['layer']) === 'ROAD' ? was?.['kind'] || null : use || owner || null }),
  };
}
