import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { InvItem, InvOptions, InvRequestRow, InvStockRow, InvStore } from '../../core/models/inv.model';
import { dateText, plural, timeText } from '../../shared/format/pj-format';
import { Ask, AskField, RegisterApi, RegisterChoice, RegisterSpec, fact } from '../../shared/register';
import { PjTone } from '../../shared/ui';
import { BUY_LISTS, InvBuyList } from './inv-buying';
import { InvCareList, careLists } from './inv-care';
import { NEED_HELP, NEED_TEXT, STANDING, can, count, expiryText, lastsText, num, qty, requestTag, rupees } from './inv-utils';

export type InvPaperKind = 'slip' | 'transfer' | 'order';

/** What a list can ask its page to do. */
export interface InvHooks {
  go: (key: string) => void;
  /** Labels to print: an address after /s/, a name and a code each. */
  labels: (rows: InvLabel[]) => void;
  /** Shows a paper to print. */
  paper: (kind: InvPaperKind, no: string) => void;
  api: RegisterApi;
}
export interface InvLabel { path: string; name: string; te?: string | null; code: string; note?: string | null }

type Row = Record<string, any>;
const ALL = { value: '', text: 'All' };
const tally = (key: string) => (p: any) => p.counts?.[key];
const options = (pairs: [string, string][]) => pairs.map(([value, text]) => ({ value, text }));
const at = (v: string) => `${dateText(v)}, ${timeText(v).replace(" ", "\u00a0")}`;
const DAYS: RegisterChoice[] = [{ key: 'since', label: 'From', kind: 'date', options: [] }, { key: 'until', label: 'Until', kind: 'date', options: [] }];
const path = (...parts: string[]) => `/${parts.map(encodeURIComponent).join('/')}`;

export type InvList = InvBuyList | InvCareList | 'requests' | 'slips' | 'at-jobs' | 'items' | 'stores' | 'stock' | 'moves' | 'corrections' | 'ledger' | 'activity' | 'messages';

const storeOptions = (o: InvOptions, mine = false) => o.stores.filter((s) => !mine || s.mine).map((s) => ({ value: s.code, text: s.name }));
const storeFilter = (o: InvOptions): RegisterChoice => ({ key: 'store', label: 'Store', options: storeOptions(o) });

// ---- forms -------------------------------------------------------------------------------------------------------------------------

/** Yes or no, with what is said about it. */
export function decideAsk(heading: string, where: string, yes: string, no: string, intro?: string): Ask {
  return {
    heading, intro, path: where, saveText: 'Save the decision',
    fields: [{ key: 'approve', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: yes }, { value: 'no', text: no }] }, { key: 'note', label: 'Note', kind: 'long', optional: true, hint: 'Say why, if it is refused' }],
    rules: (v) => [[v['approve'] === 'no' && String(v['note'] || '').trim().length < 5, 'note', 'Say why it is refused']],
    body: (v) => ({ ...v, approve: v['approve'] === 'yes' }),
  };
}

export function itemAsk(o: InvOptions, x?: InvItem): Ask {
  const fuelOrAsset = (v: Row) => !v['isAsset'];
  return {
    heading: x ? `Change ${x.name}` : 'Add an item', path: x ? path('items', x.code) : '/items', method: x ? 'put' : 'post', saveText: x ? 'Save the change' : 'Add it',
    fields: [
      ...(x ? [] : [{ key: 'code', label: 'Code', kind: 'text', min: 2, hint: 'Such as PIPE110. It cannot be changed later' } as AskField]),
      { key: 'name', label: 'Name', kind: 'text', min: 3, value: x?.name }, { key: 'nameTe', label: 'Name in Telugu', kind: 'text', optional: true, value: x?.nameTe },
      { key: 'category', label: 'Kind', kind: 'select', value: x?.category, options: o.categories.map((c) => ({ value: c.code, text: c.name })) },
      { key: 'unit', label: 'Counted in', kind: 'select', value: x?.unit, options: o.units.map((u) => ({ value: u, text: u })) },
      { key: 'need', label: 'How much it is needed', kind: 'choice', value: x?.need || 'E', options: ['V', 'E', 'D'].map((k) => ({ value: k, text: NEED_TEXT[k], help: NEED_HELP[k] })) },
      { key: 'isAsset', label: 'It is kept and used again, not used up', kind: 'tick', optional: true, value: x?.isAsset },
      { key: 'shelfDays', label: 'Keeps for (days)', kind: 'number', min: 1, max: 7300, optional: true, value: x?.shelfDays, hint: 'Leave it empty if it does not go bad. If set, every lot needs its last day', when: fuelOrAsset },
      { key: 'hazardous', label: 'It is dangerous to handle', kind: 'tick', optional: true, value: x?.hazardous },
      { key: 'careNote', label: 'How to keep and handle it', kind: 'long', optional: true, value: x?.careNote, hint: 'Shown to whoever gives it out' },
      { key: 'minQty', label: 'Least to keep', kind: 'number', min: 0, value: x?.minQty ?? 0 }, { key: 'reorderQty', label: 'Order when it falls to', kind: 'number', min: 0, value: x?.reorderQty ?? 0 }, { key: 'maxQty', label: 'Most to keep', kind: 'number', min: 0, value: x?.maxQty ?? 0 },
      { key: 'leadDays', label: 'Days from order to delivery', kind: 'number', min: 0, max: 365, value: x?.leadDays ?? 15 },
      { key: 'rate', label: 'Last price for one, with tax (₹)', kind: 'money', min: 0, value: x?.rate ?? 0 }, { key: 'gstPercent', label: 'GST (%)', kind: 'number', min: 0, max: 40, value: x?.gstPercent ?? 18 },
      { key: 'gemCategory', label: 'Its name on GeM', kind: 'text', optional: true, value: x?.gemCategory }, { key: 'hsn', label: 'HSN code', kind: 'text', optional: true, value: x?.hsn },
      ...(x ? [{ key: 'isActive', label: 'In use', kind: 'tick', optional: true, value: x.isActive } as AskField] : []),
    ],
    rules: (v) => [
      [v['hazardous'] && String(v['careNote'] || '').trim().length < 5, 'careNote', 'Say how to handle it safely'],
      [Number(v['reorderQty']) < Number(v['minQty']), 'reorderQty', 'Order before it falls to the least: enter the least or more'],
      [Number(v['maxQty']) > 0 && Number(v['maxQty']) < Number(v['reorderQty']), 'maxQty', 'The most has to be more than the point to order at'],
    ],
    body: (v) => ({ ...v, code: x?.code || String(v['code']).toUpperCase() }),
  };
}

const fileField = (hint: string): AskField => ({ key: 'csv', label: 'The file', kind: 'files', accept: '.csv,text/csv', hint, send: (f) => readText(f) });

/** A small list is read here and sent as text, so every row can be checked before any is kept. */
function readText(f: File) {
  return new Observable<{ ref: string; name: string }>((to) => { f.text().then((t) => { to.next({ ref: t, name: f.name }); to.complete(); }, () => to.error({ error: { detail: 'This file could not be read.' } })); });
}

export const itemsFileAsk = (): Ask => ({
  heading: 'Add items from a file', intro: 'All the rows are checked first. If one is wrong, nothing is added and you are told which.', path: '/items/file', saveText: 'Add them',
  fields: [fileField('A CSV file with the columns Code, Name, Unit, Kind and, if you have them, Telugu, Need, Hazardous, Care, Least, Reorder, Most, Days, Price, GST, GeM, HSN')], body: (v) => ({ csv: v['csv'][0] }),
});
export const openingFileAsk = (o: InvOptions, store?: string): Ask => ({
  heading: 'Take in the opening stock', intro: 'What was in the store on the first day. An item is taken in once; after that, goods received and counts change it.', path: (v) => `/opening/file?store=${encodeURIComponent(v['store'])}`, saveText: 'Take it in',
  fields: [{ key: 'store', label: 'Store', kind: 'select', value: store, options: storeOptions(o) }, fileField('A CSV file with the columns Item, Quantity, Value and, if you have them, Shelf, Lot, Last day')], body: (v) => ({ csv: v['csv'][0] }),
});

export function storeAsk(o: InvOptions, x?: InvStore): Ask {
  return {
    heading: x ? `Change ${x.name}` : 'Open a store', path: x ? path('stores', x.code) : '/stores', method: x ? 'put' : 'post', saveText: x ? 'Save the change' : 'Open it',
    fields: [
      ...(x ? [] : [{ key: 'code', label: 'Code', kind: 'text', min: 2, hint: 'Short, such as CEN. It is printed on the shelf labels' } as AskField]),
      { key: 'name', label: 'Name', kind: 'text', min: 3, value: x?.name }, { key: 'kind', label: 'Kind', kind: 'select', value: x?.kind, options: o.storeKinds },
      { key: 'jobRef', label: 'The work it serves', kind: 'text', optional: true, value: x?.jobRef, when: (v) => v['kind'] === 'SITE' },
      { key: 'wardId', label: 'Ward', kind: 'select', optional: true, value: x?.wardId, options: o.wards.map((w) => ({ value: w.id, text: `Ward ${w.number}, ${w.name}` })) }, { key: 'address', label: 'Address', kind: 'long', optional: true, value: x?.address },
      { key: 'place', label: 'On the map', kind: 'shape', shape: 'point', optional: true, value: x?.latitude != null ? [[x.longitude, x.latitude]] : [], hint: 'Requests are sent to the nearest store that has the material' },
      { key: 'keepers', label: 'Kept by', kind: 'many', optional: true, value: x?.keepers || [], options: o.keepers || [] }, { key: 'phone', label: 'Mobile', kind: 'mobile', optional: true, value: x?.phone },
      ...(x ? [{ key: 'isActive', label: 'Open', kind: 'tick', optional: true, value: x.isActive, hint: 'A store closes only when it is empty' } as AskField] : []),
    ],
    body: ({ place, ...v }) => ({ ...v, code: x?.code || String(v['code']).toUpperCase(), longitude: place?.coordinates[0] ?? null, latitude: place?.coordinates[1] ?? null }),
  };
}

export const shelfAsk = (store: InvStore, x?: { code: string; name: string | null; isActive: boolean }): Ask => ({
  heading: x ? `Change shelf ${x.code}` : `Add a shelf to ${store.name}`, path: x ? path('stores', store.code, 'bins', x.code) : path('stores', store.code, 'bins'), method: x ? 'put' : 'post', saveText: x ? 'Save the change' : 'Add it',
  fields: [...(x ? [] : [{ key: 'code', label: 'Code', kind: 'text', min: 1, hint: 'Such as A1. It is printed on the label' } as AskField]), { key: 'name', label: 'What is kept there', kind: 'text', optional: true, value: x?.name },
    ...(x ? [{ key: 'isActive', label: 'In use', kind: 'tick', optional: true, value: x.isActive } as AskField] : [])],
  body: (v) => ({ ...v, code: x?.code || String(v['code']).toUpperCase() }),
});

type Lot = Pick<InvStockRow, 'id' | 'name' | 'unit' | 'quantity' | 'bin' | 'lotNo' | 'storeName' | 'store' | 'daysLeft'>;
const lotLine = (x: Lot) => `${qty(x.quantity, x.unit)} of ${x.name}, ${x.bin ? `shelf ${x.bin}` : 'no shelf yet'} in ${x.storeName}${x.lotNo ? `, lot ${x.lotNo}` : ''}.`;
const howMany = (x: Lot, label: string): AskField => ({ key: 'quantity', label: `${label} (${x.unit})`, kind: 'number', min: 0.001, max: x.quantity, value: x.quantity });

export const toShelfAsk = (x: Lot, api: InvHooks['api']): Ask => ({
  heading: 'Move to another shelf', intro: lotLine(x), path: path('stock', x.id, 'shelf'), saveText: 'Move it',
  fields: [howMany(x, 'How much'), { key: 'toBin', label: 'To shelf', kind: 'select', load: () => api.get<InvStore>(path('stores', x.store)).pipe(map((s) => (s.bins || []).filter((b) => b.isActive && b.code !== x.bin).map((b) => ({ value: b.code, text: `${b.code}${b.name ? `, ${b.name}` : ''}` })))) }],
});
export const lockAsk = (x: Lot): Ask => ({ heading: 'Set it apart', intro: `${lotLine(x)} It stays in the store but is not given out.`, path: path('stock', x.id, 'lock'), saveText: 'Set it apart', fields: [howMany(x, 'How much'), { key: 'reason', label: 'Why', kind: 'long', min: 5 }] });
export const unlockAsk = (x: Lot): Ask => ({ heading: 'Put it back in use', intro: lotLine(x), path: path('stock', x.id, 'unlock'), saveText: 'Put it back', fields: [howMany(x, 'How much'), { key: 'reason', label: 'Why it is fit to use', kind: 'long', min: 5 }] });
export const writeOffAsk = (x: Lot): Ask => ({
  heading: 'Ask to write it off', intro: `${lotLine(x)} It is set apart now, and taken off the books when someone else approves.`, path: '/corrections', saveText: 'Send for approval',
  fields: [{ key: 'kind', label: 'What happened', kind: 'choice', value: x.daysLeft != null && x.daysLeft < 0 ? 'EXPIRED' : '', options: [{ value: 'DAMAGED', text: 'Damaged' }, ...(x.daysLeft != null && x.daysLeft < 0 ? [{ value: 'EXPIRED', text: 'Past its last day' }] : []), { value: 'LOST', text: 'Missing' }] },
    howMany(x, 'How much'), { key: 'reason', label: 'How it happened', kind: 'long', min: 5 }, { key: 'papers', label: 'Photos or papers', kind: 'files', optional: true }],
  body: (v) => ({ ...v, stockId: x.id }),
});

/** One number for each line of a slip or a transfer. */
function lineFields(lines: Row[], left: (l: Row) => number, value: (l: Row) => number): AskField[] {
  return lines.filter((l) => left(l) > 0).map((l) => ({ key: `n${l['id']}`, label: `${l['name']} (${l['unit']})`, kind: 'number', min: 0, max: left(l), value: value(l), hint: `${qty(left(l), l['unit'])} to account for${l['lotNo'] ? `, lot ${l['lotNo']}` : ''}` }));
}
const lineAnswers = (v: Row): { id: string; n: number }[] => Object.entries(v).filter(([k]) => k.startsWith('n')).filter(([, n]) => typeof n === 'number').map(([k, n]) => ({ id: k.slice(1), n: n as number }));

export const returnAsk = (x: Row): Ask => ({
  heading: `Take back from ${x['givenTo']}`, intro: 'Count what came back. It goes into stock at the cost it was given at.', path: path('slips', x['slipNo'], 'return'), saveText: 'Take it back',
  fields: [...lineFields(x['lines'], (l) => l['out'], () => 0), { key: 'damaged', label: 'Its condition', kind: 'choice', value: 'no', options: [{ value: 'no', text: 'Good, can be given again' }, { value: 'yes', text: 'Damaged', help: 'It is set apart until someone decides' }] },
    { key: 'note', label: 'Note', kind: 'text', optional: true }],
  rules: (v) => [[!lineFields(x['lines'], (l) => l['out'], () => 0).some((f) => Number(v[f.key]) > 0), lineFields(x['lines'], (l) => l['out'], () => 0)[0]?.key || 'note', 'Enter how much came back']],
  body: (v) => ({ note: v['note'], lines: lineAnswers(v).filter((l) => l.n > 0).map((l) => ({ lineId: l.id, quantity: l.n, damaged: v['damaged'] === 'yes' })) }),
  done: () => 'Taken back. The stock and the job’s cost are updated.',
});
export const usedAsk = (x: Row): Ask => ({
  heading: 'Record what was used', intro: `On ${x['jobTitle'] || x['jobRef'] || x['departmentName']}. What is not used should come back to the store.`, path: path('slips', x['slipNo'], 'used'), saveText: 'Save it',
  fields: [...lineFields(x['lines'], (l) => l['out'], (l) => l['out']), { key: 'note', label: 'Note', kind: 'text', optional: true }],
  body: (v) => ({ note: v['note'], lines: lineAnswers(v).filter((l) => l.n > 0).map((l) => ({ lineId: l.id, quantity: l.n })) }),
});

export const sendAsk = (o: InvOptions, api: InvHooks['api'], from?: string, item?: string): Ask => ({
  heading: 'Send stock to another store', intro: 'It leaves this store now and is on the way until the other store counts it in.', path: '/transfers', saveText: 'Send it',
  fields: [
    { key: 'fromStore', label: 'From', kind: 'select', value: from || (o.stores.filter((s) => s.mine).length === 1 ? o.stores.find((s) => s.mine)!.code : ''), options: storeOptions(o, true) }, { key: 'toStore', label: 'To', kind: 'select', options: storeOptions(o) },
    { key: 'lines', label: 'What is sent', kind: 'rows', one: 'item', value: [{ item: item || '', quantity: '' }], cells: [{ key: 'item', label: 'Item code', kind: 'text' }, { key: 'quantity', label: 'Quantity', kind: 'number', min: 0.001 }] },
    { key: 'reason', label: 'Why', kind: 'text', min: 5 }, { key: 'carriedBy', label: 'Carried by', kind: 'text', optional: true }, { key: 'vehicleNo', label: 'Vehicle', kind: 'text', optional: true },
  ],
  rules: (v) => [[!!v['toStore'] && v['toStore'] === v['fromStore'], 'toStore', 'Choose a different store']],
  body: (v) => ({ ...v, lines: v['lines'].map((l: Row) => ({ ...l, item: String(l['item']).toUpperCase() })) }),
});
export const arrivedAsk = (x: Row): Ask => ({
  heading: `Count in ${x['transferNo']}`, intro: `Sent from ${x['fromName']}. Count each item and enter what really arrived; anything missing stays open until it is explained.`, path: path('transfers', x['transferNo'], 'arrived'), saveText: 'Take it in',
  fields: [...lineFields(x['lines'], (l) => l['missing'], (l) => l['missing']), { key: 'bin', label: 'Onto shelf', kind: 'text', optional: true, hint: 'It can be put on its shelf later' }, { key: 'note', label: 'Note', kind: 'text', optional: true, hint: 'Such as: one bag torn' }],
  body: (v) => ({ lines: lineAnswers(v).map((l) => ({ lineId: l.id, quantity: l.n, bin: v['bin'], note: v['note'] })) }),
});
export const lostAsk = (x: Row): Ask => {
  const open = (x['lines'] as Row[]).filter((l) => l['missing'] - l['askedLost'] > 0);
  return {
    heading: 'Explain what is missing', intro: 'It is written off once someone else approves.', path: path('transfers', x['transferNo'], 'lost'), saveText: 'Send for approval',
    fields: [{ key: 'lineId', label: 'Item', kind: 'select', value: open.length === 1 ? open[0]['id'] : '', options: open.map((l) => ({ value: l['id'], text: `${l['name']}, ${qty(l['missing'] - l['askedLost'], l['unit'])} missing` })) },
      { key: 'quantity', label: 'How much', kind: 'number', min: 0.001, value: open.length === 1 ? open[0]['missing'] - open[0]['askedLost'] : '' }, { key: 'reason', label: 'What happened', kind: 'long', min: 5 }],
  };
};
export const reasonAsk = (heading: string, where: string, saveText: string, intro?: string): Ask => ({ heading, intro, path: where, saveText, danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] });

// ---- lists -------------------------------------------------------------------------------------------------------------------------

const TRANSFER_TONE: Record<string, PjTone> = { SENT: 'info', SHORT: 'pending', RECEIVED: 'done', CANCELLED: 'neutral' };

const LISTS: Record<InvList, (o: InvOptions, h: InvHooks) => RegisterSpec<any>> = {
  ...BUY_LISTS,
  ...careLists({ writeOff: writeOffAsk, send: sendAsk, file: fileField }),
  requests: (o, h): RegisterSpec<InvRequestRow> => {
    const all = can(o, 'request.view'), decides = can(o, 'request.approve');
    const groups = [
      ...(all || decides ? [{ value: 'open', text: 'All open', count: tally('open') }] : []),
      ...(decides ? [{ value: 'decide', text: 'For you to decide', count: tally('decide') }] : []), ...(can(o, 'stock.give') ? [{ value: 'give', text: 'Ready to give', count: tally('give') }] : []),
      ...(can(o, 'buy.view') ? [{ value: 'buy', text: 'Waiting for stock', count: tally('buy') }] : []), ...(can(o, 'request.ask') ? [{ value: 'mine', text: 'Asked by me', count: tally('mine') }] : []),
      ...(all || decides ? [{ value: 'all', text: 'All', count: tally('all') }] : []),
    ];
    return {
      path: '/requests', label: 'Requests for material', one: 'request', many: 'requests', placeholder: 'Number, job, item or person', icon: 'ri-file-list-3-line', emptyHeading: 'No requests here', emptyText: 'Requests appear here as crews and offices ask for material.', exports: all,
      groupKey: 'view', groups, filters: all ? [{ key: 'department', label: 'Department', options: o.departments.map((d) => ({ value: d.code, text: d.name })) }] : [],
      id: (x) => x.requestNo, title: (x) => x.jobTitle || x.items[0], tag: requestTag,
      columns: [
        { head: 'For', text: (x) => x.jobTitle || x.jobTypeText, noteHead: 'Number', note: (x) => x.requestNo },
        { head: 'What was asked', text: (x) => x.items.slice(0, 2).join('; ') + (x.items.length > 2 ? ` and ${x.items.length - 2} more` : '') },
        { head: 'Asked by', text: (x) => x.askedBy, noteHead: 'Department', note: (x) => x.departmentName, from: 'lg' },
        { head: 'Needed by', text: (x) => dateText(x.neededBy), noteHead: 'Urgent', note: (x) => (x.urgent ? 'Urgent' : '') },
        { head: 'Store', text: (x) => x.storeName || '', from: 'lg' },
      ],
      facts: () => [], opens: (x) => h.go(`requests/${x.requestNo}`), add: can(o, 'request.ask') ? [{ text: 'Ask for material', run: () => h.go('ask') }] : [],
    };
  },

  slips: (o, h) => ({
    path: '/slips', label: 'Slips', one: 'slip', many: 'slips', placeholder: 'Slip, request, job, item or person', icon: 'ri-hand-coin-line', emptyHeading: 'No slips here', emptyText: 'A slip is made each time material is given out.', exports: true,
    groupKey: 'view', groups: [{ value: 'today', text: 'Given today', count: tally('today') }, { value: 'out', text: 'Not yet used or returned', count: tally('out') }, { value: 'all', text: 'All', count: tally('all') }], filters: [storeFilter(o)],
    id: (x) => x['slipNo'], title: (x) => `${x['slipNo']}, ${x['givenTo']}`, tag: (x) => (x['stillOut'] || x['lines']?.some((l: Row) => l['out'] > 0) ? { tone: 'pending', text: 'Some still out' } : { tone: 'done', text: 'Accounted for' }),
    columns: [
      { head: 'Given to', text: (x) => x['givenTo'], noteHead: 'Number', note: (x) => x['slipNo'] }, { head: 'What was given', text: (x) => x['items'].join('; ') },
      { head: 'For', text: (x) => x['jobTitle'] || x['departmentName'], noteHead: 'Request', note: (x) => x['requestNo'] || '', from: 'lg' }, { head: 'When', text: (x) => at(x['givenAt']), noteHead: 'Store', note: (x) => x['storeName'], from: 'md' },
    ],
    detail: (x) => path('slips', x['slipNo']),
    facts: (x) => [...fact('Given to', x['givenTo']), ...fact('Mobile', x['mobile'], true), ...fact('For', x['jobTitle'] || x['jobRef']), ...fact('Department', x['departmentName']), ...fact('From', x['storeName']), ...fact('Given by', x['givenBy']), ...fact('When', at(x['givenAt'])), ...(x['cost'] != null ? fact('Cost to the job', rupees(x['cost'])) : [])],
    actions: (x) => [
      ...(x['may']?.takeBack ? [{ text: 'Take back', ask: () => returnAsk(x) }] : []), ...(x['may']?.use ? [{ text: 'Record what was used', ask: () => usedAsk(x) }] : []),
      { text: 'Print the slip', run: () => h.paper('slip', x['slipNo']) }, ...(x['requestNo'] ? [{ text: 'Open the request', run: () => h.go(`requests/${x['requestNo']}`) }] : []),
    ],
  }),

  'at-jobs': (o, h) => ({
    path: '/at-jobs', label: 'Material at the works', one: 'item', many: 'items', placeholder: 'Job, item or person', icon: 'ri-tools-line', emptyHeading: 'Nothing is lying at a work', emptyText: 'Material given out appears here until it is used or returned.', exports: true,
    filters: [{ key: 'department', label: 'Department', options: o.departments.map((d) => ({ value: d.code, text: d.name })) }, { key: 'days', label: 'Out for', options: options([['7', 'More than a week'], ['30', 'More than a month'], ['90', 'More than three months']]) }],
    id: (x) => `${x['slipNo']}-${x['item']}-${x['jobRef']}`, title: (x) => x['name'], stateHead: 'Out for', tag: (x) => ({ tone: x['days'] > 30 ? 'problem' : x['days'] > 7 ? 'pending' : 'neutral', text: x['days'] ? plural(x['days'], 'day') : 'Today' }),
    columns: [
      { head: 'The job', text: (x) => x['jobTitle'] || x['jobRef'] || x['departmentName'], noteHead: 'Job number', note: (x) => x['jobRef'] || '' }, { head: 'Item', text: (x) => x['name'] },
      { head: 'Given', text: (x) => qty(x['given'], x['unit']), num: true, from: 'md' }, { head: 'Used', text: (x) => qty(x['used'], x['unit']), num: true, from: 'lg' }, { head: 'Returned', text: (x) => qty(x['returned'], x['unit']), num: true, from: 'lg' },
      { head: 'Still there', text: (x) => qty(x['out'], x['unit']), num: true }, { head: 'With', text: (x) => x['givenTo'], from: 'lg' },
    ],
    facts: (x) => [...fact('Job', x['jobTitle'] || x['jobRef']), ...fact('Department', x['departmentName']), ...fact('Given', qty(x['given'], x['unit'])), ...fact('Used', qty(x['used'], x['unit'])), ...fact('Returned', qty(x['returned'], x['unit'])), ...fact('Still there', qty(x['out'], x['unit'])), ...fact('With', x['givenTo']), ...fact('Since', dateText(x['since'])), ...fact('Slip', x['slipNo'], true)],
    actions: (x) => [{ text: 'Open the slip', run: () => h.go(`slips?view=all&search=${x['slipNo']}`) }],
  }),

  items: (o, h): RegisterSpec<InvItem> => ({
    path: '/items', label: 'Items', one: 'item', many: 'items', placeholder: 'Name, Telugu name or code', icon: 'ri-price-tag-3-line', emptyHeading: 'No items here', emptyText: 'Add the items your stores keep, one at a time or from a file.', exports: true,
    groupKey: 'standing', groups: [ALL, { value: 'OUT', text: 'None left', count: tally('out') }, { value: 'LOW', text: 'Below the least', count: tally('low') }, { value: 'REORDER', text: 'Time to order', count: tally('reorder') }, { value: 'OVER', text: 'More than needed' }],
    filters: [{ key: 'category', label: 'Kind', options: o.categories.map((c) => ({ value: c.code, text: c.name })) }, { key: 'need', label: 'Need', options: ['V', 'E', 'D'].map((k) => ({ value: k, text: NEED_TEXT[k] })) }, { key: 'closed', label: 'Show', options: [{ value: 'true', text: 'Items no longer used too' }] }],
    id: (x) => x.code, title: (x) => x.name, tag: (x) => (x.isActive ? STANDING[x.standing] : { tone: 'neutral', text: 'No longer used' }),
    columns: [
      { head: 'Item', text: (x) => x.name, noteHead: 'Code', note: (x) => x.code }, { head: 'Kind', text: (x) => x.categoryName, from: 'lg' },
      { head: 'Free to give', text: (x) => qty(x.free, x.unit), num: true, progress: true, meter: (x) => (x.maxQty > 0 ? Math.min(100, (100 * x.free) / x.maxQty) : null) },
      { head: 'Kept aside', text: (x) => (x.kept ? qty(x.kept, x.unit) : ''), num: true, from: 'lg' }, { head: 'How long', text: (x) => lastsText(x).replace('Lasts about ', '').replace('Lasts over', 'Over'), from: 'md' },
      ...(can(o, 'value.view') ? [{ head: 'Worth', text: (x: InvItem) => rupees(x.value), num: true, from: 'lg' as const }] : []),
    ],
    facts: () => [], opens: (x) => h.go(`items/${x.code}`), add: can(o, 'items.manage') ? [{ text: 'Add an item', ask: () => itemAsk(o) }, { text: 'From a file', ask: itemsFileAsk }] : [],
  }),

  stores: (o, h): RegisterSpec<InvStore> => ({
    path: '/stores', label: 'Stores', one: 'store', many: 'stores', placeholder: 'Name, code or address', icon: 'ri-store-3-line', emptyHeading: 'No stores yet', emptyText: 'Open the central store first, then the others.', filters: [{ key: 'kind', label: 'Kind', options: o.storeKinds }],
    id: (x) => x.code, title: (x) => x.name, tag: (x) => (!x.isActive ? { tone: 'neutral', text: 'Closed' } : x.setApart ? { tone: 'pending', text: `${count(x.setApart)} set apart` } : { tone: 'done', text: 'Open' }),
    columns: [
      { head: 'Store', text: (x) => x.name, noteHead: 'Code', note: (x) => x.code }, { head: 'Kind', text: (x) => x.kindText, noteHead: 'Ward', note: (x) => (x.wardNumber ? `Ward ${x.wardNumber}` : ''), from: 'md' }, { head: 'Kept by', text: (x) => x.keeperNames.join(', ') || 'The stores officer', from: 'lg' },
      { head: 'Items', text: (x) => count(x.items), num: true }, { head: 'Shelves', text: (x) => count(x.shelves), num: true, from: 'lg' }, ...(can(o, 'value.view') ? [{ head: 'Worth', text: (x: InvStore) => rupees(x.value), num: true, from: 'md' as const }] : []),
    ],
    facts: () => [], opens: (x) => h.go(`stores/${x.code}`), add: can(o, 'stores.manage') ? [{ text: 'Open a store', ask: () => storeAsk(o) }] : [],
  }),

  stock: (o, h): RegisterSpec<InvStockRow> => ({
    path: '/stock', label: 'Stock on the shelves', one: 'lot', many: 'lots', placeholder: 'Item, code, lot or shelf', icon: 'ri-archive-stack-line', emptyHeading: 'Nothing here', emptyText: 'Goods taken in appear here with their shelf, lot and last day.', exports: true,
    groups: [ALL, { value: 'GOOD', text: 'Can be given' }, { value: 'APART', text: 'Set apart' }], filters: [storeFilter(o), { key: 'within', label: 'Last day', options: options([['0', 'Passed'], ['30', 'Within 30 days'], ['60', 'Within 60 days'], ['90', 'Within 90 days']]) }],
    id: (x) => x.id, title: (x) => x.name, tag: (x) => (x.state === 'LOCKED' ? { tone: 'pending', text: 'Set apart' } : expiryText(x.daysLeft)?.tone === 'problem' ? { tone: 'problem', text: expiryText(x.daysLeft)!.text } : { tone: 'done', text: 'Can be given' }),
    columns: [
      { head: 'Item', text: (x) => x.name, noteHead: 'Code', note: (x) => x.item }, { head: 'Shelf', text: (x) => x.bin || 'No shelf yet', noteHead: 'Store', note: (x) => x.storeName }, { head: 'Quantity', text: (x) => qty(x.quantity, x.unit), num: true },
      { head: 'Lot', text: (x) => x.lotNo || '', from: 'lg' }, { head: 'Last day', text: (x) => (x.expiresOn ? dateText(x.expiresOn) : ''), noteHead: 'Left', note: (x) => expiryText(x.daysLeft)?.text || '', from: 'md' },
    ],
    facts: (x) => [...fact('Store', x.storeName), ...fact('Shelf', x.bin || 'None yet'), ...fact('Quantity', qty(x.quantity, x.unit)), ...fact('Lot', x.lotNo, true), ...fact('Last day', x.expiresOn && `${dateText(x.expiresOn)}, ${expiryText(x.daysLeft)!.text.toLowerCase()}`), ...fact('Here since', dateText(x.since)), ...fact('Set apart because', x.lockedFor)],
    actions: (x) => [
      ...(x.canWork && can(o, 'stock.move') && x.state === 'GOOD' ? [{ text: 'Move to a shelf', ask: () => toShelfAsk(x, h.api) }, { text: 'Set apart', ask: () => lockAsk(x) }] : []),
      ...(x.state === 'LOCKED' && can(o, 'correct.approve') && can(o, 'stock.move') ? [{ text: 'Put back in use', ask: () => unlockAsk(x) }] : []),
      ...(x.canWork && can(o, 'correct.ask') ? [{ text: 'Ask to write it off', ask: () => writeOffAsk(x) }] : []), { text: 'Open the item', run: () => h.go(`items/${x.item}`) },
    ],
  }),

  moves: (o, h) => ({
    path: '/transfers', label: 'Stock between stores', one: 'transfer', many: 'transfers', placeholder: 'Number, item, vehicle or person', icon: 'ri-truck-line', emptyHeading: 'Nothing here', emptyText: 'Stock sent from one store to another appears here until it is counted in.', exports: true,
    groupKey: 'view', groups: [{ value: 'open', text: 'On the way', count: tally('open') }, { value: 'late', text: 'Late', count: tally('late') }, { value: 'short', text: 'Something missing', count: tally('short') }, { value: 'all', text: 'All', count: tally('all') }], filters: [storeFilter(o)],
    id: (x) => x['transferNo'], title: (x) => `${x['fromName']} to ${x['toName']}`, tag: (x) => (x['late'] ? { tone: 'problem', text: `${x['stateText']}, late` } : { tone: TRANSFER_TONE[x['state']] || 'neutral', text: x['stateText'] }),
    columns: [{ head: 'From', text: (x) => x['fromName'], noteHead: 'Number', note: (x) => x['transferNo'] }, { head: 'To', text: (x) => x['toName'] }, { head: 'What', text: (x) => x['items'].join('; ') }, { head: 'Sent', text: (x) => dateText(x['sentAt']), noteHead: 'By', note: (x) => x['sentBy'], from: 'lg' }],
    detail: (x) => path('transfers', x['transferNo']),
    facts: (x) => [...fact('Number', x['transferNo'], true), ...fact('Why', x['reason']), ...fact('Sent by', x['sentBy']), ...fact('Sent', at(x['sentAt'])), ...fact('Expected by', dateText(x['dueOn'])), ...fact('Carried by', x['carriedBy']), ...fact('Vehicle', x['vehicleNo'], true), ...fact('Received by', x['receivedBy']), ...fact('Received', x['receivedAt'] && at(x['receivedAt']))],
    actions: (x) => [
      ...(x['may']?.receive ? [{ text: 'Count it in', ask: () => arrivedAsk(x) }] : []), ...(x['may']?.reportLost ? [{ text: 'Explain what is missing', ask: () => lostAsk(x) }] : []), { text: 'Print the note', run: () => h.paper('transfer', x['transferNo']) },
      ...(x['may']?.callBack ? [{ text: 'Call it back', danger: true, ask: () => reasonAsk('Call it back', path('transfers', x['transferNo'], 'cancel'), 'Call it back', 'The stock goes back to the shelves it came from.') }] : []),
    ],
    add: [{ text: 'Send stock', ask: () => sendAsk(o, h.api) }],
  }),

  corrections: (o, h) => ({
    path: '/corrections', label: 'Corrections', one: 'correction', many: 'corrections', placeholder: 'Number, item or reason', icon: 'ri-scales-line', emptyHeading: 'Nothing here', emptyText: 'Damaged, expired or missing stock is asked for here from its shelf, and approved by someone else.', exports: true,
    groups: [{ value: 'ASKED', text: 'To decide', count: tally('asked') }, { value: 'APPROVED', text: 'Approved', count: tally('approved') }, { value: 'REFUSED', text: 'Refused', count: tally('refused') }, { ...ALL, count: tally('all') }],
    id: (x) => x['correctionNo'], title: (x) => `${x['kindText']}: ${x['name']}`, tag: (x) => (x['state'] === 'ASKED' ? { tone: 'pending', text: x['mayDecide'] ? 'For you to decide' : x['needs'] === 'COMMISSIONER' ? 'For the Commissioner' : 'For an officer' } : x['state'] === 'APPROVED' ? { tone: 'done', text: 'Approved' } : { tone: 'problem', text: 'Refused' }),
    columns: [
      { head: 'Item', text: (x) => x['name'], noteHead: 'Number', note: (x) => x['correctionNo'] }, { head: 'What happened', text: (x) => x['kindText'], noteHead: 'Reason', note: (x) => x['reason'] }, { head: 'Change', text: (x) => (x['quantity'] > 0 ? '+' : '−') + qty(Math.abs(x['quantity']), x['unit']), num: true },
      ...(can(o, 'value.view') ? [{ head: 'Worth', text: (x: Row) => rupees(Math.abs(x['value'] ?? x['estValue'] ?? 0)), num: true, from: 'md' as const }] : []), { head: 'Asked by', text: (x) => x['askedBy'], noteHead: 'Store', note: (x) => x['store'], from: 'lg' },
    ],
    facts: (x) => [...fact('Number', x['correctionNo'], true), ...fact('Change', (x['quantity'] > 0 ? '+' : '−') + qty(Math.abs(x['quantity']), x['unit'])), ...fact('Store', x['store']), ...fact('Shelf', x['bin']), ...fact('Lot', x['lotNo'], true), ...(can(o, 'value.view') ? fact('Worth', rupees(Math.abs(x['value'] ?? x['estValue'] ?? 0))) : []), ...fact('Reason', x['reason']), ...fact('Asked by', x['askedBy']), ...fact('Asked', at(x['askedAt'])), ...fact('Decided by', x['decidedBy']), ...fact('Note', x['decideNote'])],
    actions: (x) => [...(x['mayDecide'] ? [{ text: 'Decide', ask: () => decideAsk(`Decide ${x['correctionNo']}`, path('corrections', x['correctionNo'], 'decide'), 'Approve: change the stock and the books', 'Refuse: leave the stock as it is', x['reason']) }] : []), { text: 'Open the item', run: () => h.go(`items/${x['item']}`) }],
  }),

  ledger: (o, h) => ({
    path: '/moves', label: 'Stock register', one: 'movement', many: 'movements', placeholder: 'Item, slip, order, job or person', icon: 'ri-book-read-line', emptyHeading: 'Nothing has moved yet', emptyText: 'Every quantity that comes in or goes out is written down here by itself.', exports: true,
    filters: [storeFilter(o), { key: 'kind', label: 'What happened', options: options([['OPENING', 'Opening stock'], ['RECEIPT', 'Goods received'], ['ISSUE', 'Given out'], ['RETURN', 'Brought back'], ['SENT', 'Sent to another store'], ['ARRIVED', 'Came from another store'], ['CORRECTION', 'Corrected'], ['DISPOSAL', 'Disposed of']]) }, ...DAYS],
    id: (x) => String(x['number']), title: (x) => `${x['kindText']}: ${x['name']}`, stateHead: 'What happened', tag: (x) => ({ tone: x['quantity'] > 0 ? 'done' : 'neutral', text: x['kindText'] }),
    columns: [
      { head: 'Item', text: (x) => x['name'], noteHead: 'Code', note: (x) => x['item'] }, { head: 'Quantity', text: (x) => (x['quantity'] > 0 ? '+' : '−') + qty(Math.abs(x['quantity']), x['unit']), num: true },
      ...(can(o, 'value.view') ? [{ head: 'Worth', text: (x: Row) => (num(x['value']) ? rupees(Math.abs(num(x['value'])!)) : ''), num: true, from: 'md' as const }] : []), { head: 'Store', text: (x) => x['store'], noteHead: 'Shelf', note: (x) => (x['bin'] ? `Shelf ${x['bin']}` : ''), from: 'md' },
      { head: 'Number', text: (x) => x['refNo'] || '', from: 'lg' }, { head: 'When', text: (x) => at(x['at']), noteHead: 'By', note: (x) => x['by'], from: 'lg' },
    ],
    facts: (x) => [...fact('Quantity', (x['quantity'] > 0 ? '+' : '−') + qty(Math.abs(x['quantity']), x['unit'])), ...(num(x['value']) ? fact('Worth', rupees(Math.abs(x['value']))) : []), ...fact('Store', x['store']), ...fact('Shelf', x['bin']), ...fact('Lot', x['lotNo'], true), ...fact('Number', x['refNo'], true), ...fact('Job', x['jobRef'], true), ...fact('By', x['by']), ...fact('When', at(x['at'])), ...fact('Note', x['note'])],
    actions: (x) => [{ text: 'Open the item', run: () => h.go(`items/${x['item']}`) }],
  }),

  activity: (_o, h) => ({
    path: '/activity', label: 'Activity in the stores', one: 'entry', many: 'entries', placeholder: 'Number, person or what was done', icon: 'ri-history-line', emptyHeading: 'Nothing done yet', emptyText: 'Every step taken in the stores is written down here by itself.', exports: true,
    groupKey: 'area', groups: [ALL, ...options([['REQUESTS', 'Requests and slips'], ['STOCK', 'Items and stock'], ['BUYING', 'Buying'], ['CHECKS', 'Counts and disposal'], ['SETUP', 'Settings']])], filters: DAYS,
    id: (x) => x['id'], title: (x) => x['text'], tag: (x) => ({ tone: 'neutral', text: x['areaText'] }), stateHead: 'Part',
    columns: [{ head: 'What was done', text: (x) => x['text'], noteHead: 'Number', note: (x) => x['no'] || '' }, { head: 'By', text: (x) => x['actor'] }, { head: 'When', text: (x) => at(x['at']), from: 'md' }],
    facts: (x) => [...fact('By', x['actor']), ...fact('When', at(x['at'])), ...fact('Number', x['no'], true), ...fact('From the computer at', x['address'])],
    actions: (x) => (x['no'] && x['page'] ? [{ text: 'Open the record', run: () => h.go(linkOf(x['page'], x['no'])) }] : []),
  }),

  messages: (_o, h) => ({
    path: '/messages', label: 'Messages sent', one: 'message', many: 'messages', placeholder: 'Person, words or number', icon: 'ri-message-2-line', emptyHeading: 'No messages yet', emptyText: 'What people are told about their requests appears here.', exports: true, filters: DAYS,
    id: (x) => x['id'], title: (x) => x['no'] || 'Message', tag: (x) => (x['state'] === 'NO_NUMBER' ? { tone: 'pending', text: 'No mobile number' } : { tone: 'neutral', text: 'Kept here' }),
    columns: [{ head: 'To', text: (x) => x['to'] || 'Nobody' }, { head: 'What it said', text: (x) => x['text'] }, { head: 'When', text: (x) => at(x['at']), from: 'md' }],
    facts: (x) => [...fact('To', x['to']), ...fact('About', x['no'], true), ...fact('When', at(x['at'])), ...fact('What it said', x['text'])],
    actions: (x) => (x['no'] && x['page'] ? [{ text: 'Open the record', run: () => h.go(linkOf(x['page'], x['no'])) }] : []),
  }),
};

/** Where a record named elsewhere is seen: a page of its own, or its list searched for it. */
export function linkOf(page: string, no: string): string {
  const own: Record<string, string> = { request: 'requests', item: 'items', store: 'stores', purchase: 'purchases', order: 'orders', receipt: 'receipts', vehicle: 'vehicles', worker: 'workers', tool: 'tools', count: 'counts', disposal: 'disposals' };
  if (page === 'plan') return 'plan/year';
  if (own[page]) return `${own[page]}/${no}`;
  const list: Record<string, string> = { slip: 'slips?view=all', transfer: 'moves?view=all', corrections: 'corrections?state=' };
  return `${list[page] || page}${(list[page] || page).includes('?') ? '&' : '?'}search=${encodeURIComponent(no)}`;
}

export const INV_LISTS = new Set<string>(Object.keys(LISTS));
export const invSpec = (kind: InvList, o: InvOptions, h: InvHooks): RegisterSpec<any> => LISTS[kind](o, h);
