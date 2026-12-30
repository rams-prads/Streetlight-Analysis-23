import { map, shareReplay, tap } from 'rxjs/operators';
import {
  InvCountRow, InvCountSetup, InvDisposal, InvDisposalRow, InvExpiryRow, InvFill, InvFillRow, InvItemDetail, InvOptions, InvPage, InvStockRow, InvTool, InvToolRow, InvVehicle, InvVehicleRow, InvWay, InvWorker, InvWorkerRow,
} from '../../core/models/inv.model';
import { dateText, plural } from '../../shared/format/pj-format';
import { Ask, AskField, AskValues, RegisterApi, RegisterSpec, fact } from '../../shared/register';
import { PjTone } from '../../shared/ui';
import { newKey } from '../water/water-utils';
import type { InvHooks } from './inv-registers';
import { aboutQty, can, count, dayFrom, expiryText, num, qty, roughly, rupees, sum } from './inv-utils';

/** Lists and forms for looking after what the stores have: last days, fuel, safety gear, tools, counts and disposal. */
type Row = Record<string, any>;
const tally = (key: string) => (p: any) => p.counts?.[key];
const group = (value: string, text: string) => ({ value, text, count: tally(value) });
const url = (...parts: string[]) => `/${parts.map(encodeURIComponent).join('/')}`;
const words = (v: unknown): string | null => String(v ?? '').trim() || null;

export type InvCareList = 'expiry' | 'vehicles' | 'fuel' | 'workers' | 'gear-needed' | 'gear' | 'tools' | 'counts' | 'disposals';

/** Pages of one kind, shown as tabs above each other's lists. */
export const CARE_TABS: { section: InvCareList; text: string }[][] = [
  [{ section: 'workers', text: 'Workers' }, { section: 'gear-needed', text: 'Needed soon' }, { section: 'gear', text: 'What was given' }],
  [{ section: 'vehicles', text: 'Vehicles' }, { section: 'fuel', text: 'Every fill' }],
];
export const tabsOf = (section: string) => CARE_TABS.find((set) => set.some((t) => t.section === section)) || [];

// ---- fuel ------------------------------------------------------------------------------------------------------------------------------

type Meter = 'KM' | 'HOURS';
/** What a vehicle does with its fuel: "3.2 km a litre", or for a machine "4 litres an hour". */
export const rateText = (meter: Meter, v: number | null | undefined): string => (v == null ? '' : meter === 'KM' ? `${count(v)} km a litre` : `${count(v)} litres an hour`);
export const readingText = (meter: Meter, v: number | null | undefined): string => (v == null ? '' : `${count(v)} ${meter === 'KM' ? 'km' : 'hours'}`);
export function offText(off: number | null | undefined): string {
  const n = Math.round(off ?? 0);
  return off == null ? '' : n === 0 ? 'as normal' : n > 0 ? `${n}% more fuel than normal` : `${-n}% less fuel than normal`;
}
export const fillTag = (x: Pick<InvFill, 'state' | 'outcomeText'>): { tone: PjTone; text: string } => (x.state === 'ODD' ? { tone: 'problem', text: 'To look into' } : x.state === 'LOOKED' ? { tone: 'info', text: x.outcomeText || 'Looked into' } : { tone: 'done', text: 'In order' });
export function vehicleTag(x: Pick<InvVehicleRow, 'isActive' | 'odd' | 'perLitre'>): { tone: PjTone; text: string } {
  return !x.isActive ? { tone: 'neutral', text: 'No longer used' } : x.odd ? { tone: 'problem', text: `${plural(x.odd, 'fill')} to look into` } : x.perLitre == null ? { tone: 'neutral', text: 'Not enough known yet' } : { tone: 'done', text: 'In order' };
}

export function vehicleAsk(api: RegisterApi, x?: InvVehicle): Ask {
  const from = (key: string) => () => api.get<Record<string, any>>('/vehicles/setup').pipe(map((s) => (s[key] as Row[]).filter((r) => !r['taken'] || r['value'] === x?.waterVehicle).map((r) => ({ value: String(r['value']), text: String(r['text']).replace(', taken', '') }))));
  return {
    heading: x ? `Change ${x.regNo}` : 'Add a vehicle', path: x ? url('vehicles', x.regNo) : '/vehicles', method: x ? 'put' : 'post', saveText: x ? 'Save the change' : 'Add it',
    fields: [
      ...(x ? [] : [{ key: 'regNo', label: 'Registration number', kind: 'text', min: 2, hint: 'For a machine without one, a number of your own such as GEN2' } as AskField]),
      { key: 'name', label: 'What it is', kind: 'text', min: 3, value: x?.name, hint: 'Such as: water tanker, 10 kL' }, { key: 'kind', label: 'Kind', kind: 'select', value: x?.kind, load: from('kinds') },
      { key: 'department', label: 'Department', kind: 'select', value: x?.department, load: from('departments') }, { key: 'fuel', label: 'Fuel', kind: 'select', value: x?.fuel, load: from('fuels') },
      { key: 'meter', label: 'Its meter shows', kind: 'choice', value: x?.meter || 'KM', options: [{ value: 'KM', text: 'Kilometres' }, { value: 'HOURS', text: 'Hours it ran' }] },
      { key: 'normal', label: 'Normal use', kind: 'number', min: 0.01, max: 1000, value: x?.normal, hint: 'Kilometres from one litre, or litres in one hour for a machine. Fuel is compared with this' },
      { key: 'tankLitres', label: 'Its tank holds (litres)', kind: 'number', min: 0.001, value: x?.tankLitres },
      { key: 'monthLimit', label: 'Most in a month (litres)', kind: 'number', min: 0.001, optional: true, value: x?.monthLimit }, { key: 'cardNo', label: 'Fuel card', kind: 'text', optional: true, value: x?.cardNo }, { key: 'driver', label: 'Driver', kind: 'text', optional: true, value: x?.driver },
      { key: 'waterVehicle', label: 'The same vehicle in Water', kind: 'select', optional: true, none: 'Not one of Water’s', value: x?.waterVehicle, load: from('waterVehicles'), hint: 'Its recorded trips are then compared with its meter' },
      ...(x ? [{ key: 'isActive', label: 'In use', kind: 'tick', optional: true, value: x.isActive } as AskField] : []),
    ],
    body: (v) => ({ ...v, regNo: x?.regNo || String(v['regNo']).toUpperCase() }),
  };
}

export function fillAsk(o: InvOptions, x: InvVehicle): Ask {
  const pump = (v: AskValues) => v['how'] !== 'STORE', unit = x.meter === 'KM' ? 'km' : 'hours', key = newKey(), mine = o.stores.filter((s) => s.mine), gives = can(o, 'stock.give') && mine.length > 0, last = x.lastOn || undefined;
  return {
    heading: `Record fuel for ${x.regNo}`, intro: x.driver ? `${x.name}. Its driver is ${x.driver}.` : x.name, path: url('vehicles', x.regNo, 'fuel'), saveText: 'Record it',
    fields: [
      { key: 'how', label: 'How it was filled', kind: 'choice', value: x.cardNo ? 'CARD' : 'COUPON', options: [{ value: 'CARD', text: 'Fuel card', help: x.cardNo ? `Card ${x.cardNo}` : undefined }, { value: 'COUPON', text: 'Coupon' }, ...(gives ? [{ value: 'STORE', text: 'From a store' }] : [])] },
      { key: 'filledOn', label: 'Filled on', kind: 'date', value: dayFrom(0), min: last, max: dayFrom(0), when: pump, missing: last ? `Choose a day from ${dateText(last)}, its last fill, to today` : 'Choose today or an earlier day' },
      { key: 'store', label: 'Store', kind: 'select', value: mine.length === 1 ? mine[0].code : '', options: mine.map((s) => ({ value: s.code, text: s.name })), when: (v) => v['how'] === 'STORE' },
      { key: 'litres', label: 'Litres', kind: 'number', min: 0.001 }, { key: 'amount', label: 'Amount on the bill (₹)', kind: 'money', min: 0.01, when: pump },
      { key: 'couponNo', label: 'Coupon number', kind: 'text', when: (v) => v['how'] === 'COUPON' }, { key: 'slipNo', label: 'Number of the pump’s bill', kind: 'text', optional: true, when: (v) => v['how'] === 'COUPON' },
      { key: 'billNo', label: 'Number of the pump’s bill', kind: 'text', when: (v) => v['how'] === 'CARD' }, { key: 'pump', label: 'Pump', kind: 'text', optional: true, when: pump },
      { key: 'fullTank', label: 'The tank was filled to the top', kind: 'tick', optional: true, value: true, hint: 'Its use is worked out from one full tank to the next' },
      { key: 'noReading', label: 'The meter cannot be read', kind: 'tick', optional: true },
      { key: 'reading', label: `The meter shows (${unit})`, kind: 'number', min: 0, when: (v) => !v['noReading'], hint: x.lastReading != null ? `It showed ${count(x.lastReading)} last time` : undefined },
      { key: 'newMeter', label: 'The meter was changed since then', kind: 'tick', optional: true, when: (v) => !v['noReading'] && x.lastReading != null && v['reading'] !== '' && Number(v['reading']) < x.lastReading },
      { key: 'noReadingBecause', label: 'Why there is no reading', kind: 'text', min: 5, when: (v) => !!v['noReading'] },
      { key: 'driver', label: 'Driver', kind: 'text', optional: true, value: x.driver }, { key: 'papers', label: 'The bill, or a photo of the meter', kind: 'files', optional: true },
    ],
    rules: (v) => [[!v['noReading'] && x.lastReading != null && v['reading'] !== '' && Number(v['reading']) < x.lastReading && !v['newMeter'], 'reading', `It showed ${count(x.lastReading)} last time. Look again, or tick that the meter was changed`]],
    body: ({ noReading: _n, billNo, ...v }) => ({ ...v, slipNo: v['how'] === 'CARD' ? billNo : v['slipNo'] ?? null, filledOn: v['filledOn'] || dayFrom(0), clientKey: key }),
  };
}
export const lookAsk = (f: Pick<InvFill, 'fillNo' | 'odd'>): Ask => ({
  heading: `Look into ${f.fillNo}`, intro: `${f.odd.join('. ')}.`, path: url('fuel', f.fillNo, 'look'), saveText: 'Save what was found',
  fields: [{ key: 'outcome', label: 'What was found', kind: 'choice', options: [{ value: 'EXPLAINED', text: 'There is a good reason' }, { value: 'REPAIR', text: 'It needs repair', help: 'The engine, the tank or the meter' }, { value: 'RECOVER', text: 'The fuel was not used for its work', help: 'The money is to be recovered' }] },
    { key: 'note', label: 'What it was', kind: 'long', min: 5 }],
});

// ---- workers and their gear --------------------------------------------------------------------------------------------------------------

export function workerTag(x: Pick<InvWorkerRow, 'due' | 'leftOn' | 'kind'>): { tone: PjTone; text: string } {
  return x.leftOn && x.leftOn <= dayFrom(0) ? { tone: 'neutral', text: 'Left' } : x.due.length ? { tone: 'pending', text: `${plural(x.due.length, 'item')} due` } : { tone: x.kind ? 'done' : 'neutral', text: x.kind ? 'Has all of it' : 'No gear is due' };
}

export function workerAsk(o: InvOptions, api: RegisterApi, x?: InvWorker): Ask {
  return {
    heading: x ? `Change ${x.name}` : 'Add a worker', path: x ? url('workers', x.workerNo) : '/workers', method: x ? 'put' : 'post', saveText: x ? 'Save the change' : 'Add them',
    fields: [
      ...(x ? [] : [{ key: 'workerNo', label: 'Worker number', kind: 'text', min: 1, hint: 'As on the pay list' } as AskField]),
      { key: 'name', label: 'Name', kind: 'text', min: 3, value: x?.name }, { key: 'department', label: 'Department', kind: 'select', value: x?.department, options: o.departments.map((d) => ({ value: d.code, text: d.name })) },
      { key: 'kind', label: 'Kind of work', kind: 'select', optional: true, none: 'Work that needs no gear', value: x?.kind, hint: 'It decides which gear is due, and how often', load: () => api.get<Row>('/workers', { limit: 1 }).pipe(map((p) => p['kinds'])) },
      { key: 'wardId', label: 'Ward', kind: 'select', optional: true, value: x?.wardId, options: o.wards.map((w) => ({ value: w.id, text: `Ward ${w.number}, ${w.name}` })) },
      { key: 'mobile', label: 'Mobile', kind: 'mobile', optional: true, value: x?.mobile }, { key: 'sizes', label: 'Sizes', kind: 'text', optional: true, value: x?.sizes, hint: 'Such as: boots 8, uniform L' },
      { key: 'joinedOn', label: 'First day', kind: 'date', max: dayFrom(0), value: x?.joinedOn }, ...(x ? [{ key: 'leftOn', label: 'Last day', kind: 'date', optional: true, value: x.leftOn, hint: 'Only when they leave the service' } as AskField] : []),
    ],
    body: (v) => ({ ...v, workerNo: x?.workerNo || String(v['workerNo']).toUpperCase() }),
  };
}

/** What is due is filled in; more than that needs a reason. */
export function gearAsk(o: InvOptions, x: InvWorker): Ask {
  const mine = o.stores.filter((s) => s.mine), key = newKey(), name = (i: number) => `n${i}`, more = (v: AskValues) => x.gear.some((g, i) => Number(v[name(i)]) > g.due);
  return {
    heading: `Give gear to ${x.name}`, intro: [x.kindText, x.sizes && `Sizes: ${x.sizes}`].filter(Boolean).join('. '), path: url('workers', x.workerNo, 'gear'), saveText: 'Give it',
    fields: [
      { key: 'store', label: 'From', kind: 'select', value: mine.length === 1 ? mine[0].code : mine.find((s) => s.kind === 'CENTRAL')?.code || '', options: mine.map((s) => ({ value: s.code, text: s.name })) },
      ...x.gear.map((g, i): AskField => ({ key: name(i), label: `${g.name} (${g.unit})`, kind: 'number', min: 0, value: g.due > 0 ? g.due : 0, hint: `${g.due > 0 ? `${qty(g.due, g.unit)} due now` : g.nextOn ? `Due again on ${dateText(g.nextOn)}` : 'Not due'}, ${g.free > 0 ? `${qty(g.free, g.unit)} in the stores` : 'none in the stores'}` })),
      { key: 'earlyBecause', label: 'Why more than is due', kind: 'text', min: 5, when: more, hint: 'Such as: torn while lifting a manhole cover' },
    ],
    rules: (v) => [[!x.gear.some((_, i) => Number(v[name(i)]) > 0), name(0), 'Enter how much is given of at least one']],
    body: (v) => ({ store: v['store'], earlyBecause: v['earlyBecause'] ?? null, clientKey: key, lines: x.gear.map((g, i) => ({ item: g.item, quantity: Number(v[name(i)]) || 0 })).filter((l) => l.quantity > 0) }),
  };
}

// ---- tools ------------------------------------------------------------------------------------------------------------------------------

const TOOL_TONE: Record<string, PjTone> = { IN: 'done', OUT: 'info', REPAIR: 'pending', LOST: 'pending', SELL: 'neutral', GONE: 'neutral' };
export function toolTag(x: Pick<InvToolRow, 'state' | 'stateText' | 'late' | 'owed'>): { tone: PjTone; text: string } {
  // one reported lost is not merely late
  return x.late && x.state === 'OUT' ? { tone: 'problem', text: `${plural(x.late, 'day')} late` } : x.owed ? { tone: 'problem', text: 'Money to recover' } : { tone: TOOL_TONE[x.state] || 'neutral', text: x.stateText };
}

/** Lends one tool; or, from a worker's page, one of the tools that lie in the store. */
export function lendAsk(api: RegisterApi, to: { tool?: InvToolRow; worker?: Pick<InvWorker, 'workerNo' | 'name'> }): Ask {
  return {
    heading: to.tool ? `Lend ${to.tool.name}` : `Lend a tool to ${to.worker!.name}`, intro: to.tool ? to.tool.toolNo : undefined, path: (v) => url('tools', to.tool?.toolNo || v['toolNo'], 'lend'), saveText: 'Lend it',
    fields: [
      ...(to.tool ? [] : [{ key: 'toolNo', label: 'Tool', kind: 'select', hint: 'Those that lie in the store in order', load: () => api.get<InvPage<InvToolRow>>('/tools', { view: 'in', limit: 100 }).pipe(map((p) => p.items.map((t) => ({ value: t.toolNo, text: `${t.name}, ${t.toolNo}` })))) } as AskField]),
      ...(to.worker ? [] : [{ key: 'worker', label: 'To', kind: 'text', hint: 'The worker’s number, as on their card' } as AskField]),
      { key: 'dueOn', label: 'To be back by', kind: 'date', min: dayFrom(0), optional: true, hint: 'If left empty, after the usual number of days' }, { key: 'jobRef', label: 'For which job', kind: 'text', optional: true },
    ],
    body: ({ toolNo: _t, ...v }) => ({ ...v, worker: to.worker?.workerNo || String(v['worker']).toUpperCase() }),
  };
}
export const toolBackAsk = (x: Pick<InvToolRow, 'toolNo' | 'name'> & { worker?: string | null }): Ask => ({
  heading: `Take back ${x.name}`, intro: x.worker ? `${x.toolNo}, from ${x.worker}.` : x.toolNo, path: url('tools', x.toolNo, 'return'), saveText: 'Take it back',
  fields: [{ key: 'damaged', label: 'Its condition', kind: 'choice', value: 'no', options: [{ value: 'no', text: 'In order' }, { value: 'yes', text: 'Broken', help: 'It waits for repair and is not lent' }] },
    { key: 'broken', label: 'What is broken', kind: 'text', min: 5, when: (v) => v['damaged'] === 'yes' }, { key: 'note', label: 'Note', kind: 'text', optional: true, when: (v) => v['damaged'] !== 'yes' }, { key: 'papers', label: 'Photo', kind: 'files', optional: true }],
  body: (v) => ({ damaged: v['damaged'] === 'yes', note: v['broken'] ?? v['note'] ?? null, papers: v['papers'] }),
});
export const toolLostAsk = (x: InvToolRow): Ask => ({
  heading: `Report ${x.name} lost`, intro: `${x.toolNo}. It is written off once someone else approves${x.worker ? `; what ${x.worker} owes for it is worked out then` : ''}.`, path: url('tools', x.toolNo, 'lost'), saveText: 'Report it', danger: true,
  fields: [{ key: 'reason', label: 'What happened', kind: 'long', min: 5 }, { key: 'papers', label: 'Statement or police report', kind: 'files', optional: true }],
});
export const recoverAsk = (x: InvTool): Ask => ({
  heading: `Settle ${rupees(x.owed)}`, intro: `${x.worker} lost ${x.name}, ${x.toolNo}.`, path: url('loans', x.loanNo!, 'recovered'), saveText: 'Settle it',
  fields: [{ key: 'how', label: 'How', kind: 'choice', value: x.may.receive ? '' : 'WAIVED', options: [...(x.may.receive ? [{ value: 'PAY', text: 'Taken from their pay' }, { value: 'CASH', text: 'Paid at the counter' }] : []), ...(x.may.waive ? [{ value: 'WAIVED', text: 'Waived' }] : [])] },
    { key: 'reference', label: !x.may.receive ? 'Why it is waived' : x.may.waive ? 'Receipt or order number, or why it is waived' : 'Receipt or order number', kind: 'text', min: 3 }],
});
const why = (heading: string, where: string, saveText: string, label: string, intro?: string): Ask => ({ heading, intro, path: where, saveText, fields: [{ key: 'reason', label, kind: 'long', min: 5 }] });
export const repairedAsk = (x: InvToolRow): Ask => why(`${x.name} is repaired`, url('tools', x.toolNo, 'repaired'), 'It can be lent again', 'What was done', x.condition ? `It was broken: ${x.condition}.` : undefined);
export const unnumberAsk = (x: InvToolRow): Ask => why(`Take the number off ${x.toolNo}`, url('tools', x.toolNo, 'unnumber'), 'Take it off', 'Why', 'It becomes ordinary stock again, for example to be sent to another store.');

/** Gives tools that lie on a shelf a number each, so that every one can be lent and followed. */
export function numberAsk(o: InvOptions, x: Pick<InvItemDetail, 'name' | 'stores' | 'unit'>): Ask {
  const lots = (x.stores || []).filter((s) => o.stores.some((m) => m.mine && m.code === s.code) && s.free > 0).flatMap((s) => s.lots.filter((l) => l.state === 'GOOD' && l.quantity >= 1).map((l) => ({ l, s })));
  const most = (id: string) => { const f = lots.find((k) => k.l.id === id); return f ? Math.floor(Math.min(f.l.quantity, f.s.free)) : 100; };
  return {
    heading: `Number each ${x.name}`, intro: 'Each gets a number and a label. From then on it is lent by its number, and you can see who has it.', path: '/tools', saveText: 'Number them',
    fields: [
      { key: 'stockId', label: 'Which', kind: 'select', value: lots.length === 1 ? lots[0].l.id : '', options: lots.map(({ l, s }) => ({ value: l.id, text: `${s.name}, ${l.bin ? `shelf ${l.bin}` : 'no shelf'}: ${qty(l.quantity, x.unit)}` })) },
      { key: 'howMany', label: 'How many', kind: 'number', min: 1, max: 100, value: lots.length === 1 ? most(lots[0].l.id) : '' }, { key: 'serials', label: 'The makers’ numbers', kind: 'long', optional: true, hint: 'One on each line, as far as they are known' },
    ],
    rules: (v) => [[!!v['stockId'] && Number(v['howMany']) > most(v['stockId']), 'howMany', `${most(v['stockId'])} at the most lie there free`], [!Number.isInteger(Number(v['howMany'] || 1)), 'howMany', 'Enter a whole number']],
    body: (v) => ({ stockId: v['stockId'], howMany: v['howMany'], serials: String(v['serials'] || '').split(/\r?\n/).map((s) => s.trim()).filter(Boolean) }),
  };
}
export const canNumber = (o: InvOptions, x: Pick<InvItemDetail, 'isAsset' | 'stores'>): boolean => can(o, 'tools.manage') && x.isAsset && !!x.stores?.some((s) => s.free >= 1 && s.lots.some((l) => l.state === 'GOOD') && o.stores.some((m) => m.mine && m.code === s.code));

// ---- counts -----------------------------------------------------------------------------------------------------------------------------

export function countTag(x: Pick<InvCountRow, 'state' | 'stateText' | 'late'>): { tone: PjTone; text: string } {
  return x.late ? { tone: 'problem', text: 'To be counted, late' } : { tone: ({ OPEN: 'pending', COUNTED: 'problem', SETTLING: 'info', DONE: 'done', STOPPED: 'neutral' } as Record<string, PjTone>)[x.state], text: x.stateText };
}

/** Who may count and what is due is read when the form opens; the rules use it from then on. */
export function countAsk(o: InvOptions, api: RegisterApi): Ask {
  let s: InvCountSetup = { people: [], stores: [] };
  const setup = api.get<InvCountSetup>('/counts/setup').pipe(tap((x) => { s = x; }), shareReplay(1));
  const store = (v: AskValues) => s.stores.find((x) => x.code === v['store']), yearly = (v: AskValues) => v['kind'] === 'YEARLY', spot = (v: AskValues) => v['kind'] === 'SPOT';
  return {
    heading: 'Start a count', intro: 'Whoever counts does not see what the books say. Differences are shown when the count is handed in.', path: '/counts', saveText: 'Start it',
    fields: [
      { key: 'kind', label: 'What kind', kind: 'choice', value: 'CYCLE', options: [{ value: 'CYCLE', text: 'What is due', help: 'Items that move the most money are counted most often' }, { value: 'YEARLY', text: 'The yearly check', help: 'Everything, by somebody who does not keep the store' }, { value: 'SPOT', text: 'A spot check', help: 'A shelf, a kind of item, or a few items' }] },
      { key: 'store', label: 'Store', kind: 'select', load: () => setup.pipe(map((all) => all.stores.map((x) => ({ value: x.code, text: `${x.name}${x.due ? `, ${plural(x.due, 'item')} due` : ''}` })))) },
      { key: 'category', label: 'Kind of item', kind: 'select', optional: true, none: 'Every kind', when: spot, options: o.categories.map((c) => ({ value: c.code, text: c.name })) }, { key: 'bin', label: 'Shelf', kind: 'text', optional: true, when: spot, hint: 'Its code, such as A1' },
      { key: 'items', label: 'Only these items', kind: 'text', optional: true, when: spot, hint: 'Their codes with commas between them' },
      { key: 'dueOn', label: 'Finished by', kind: 'date', min: dayFrom(0), value: dayFrom(7) },
      { key: 'counter', label: 'Who counts', kind: 'select', optional: true, none: 'Whoever keeps the store', load: () => setup.pipe(map((all) => all.people.map((p) => ({ value: p.value, text: p.text })))), hint: 'For the yearly check, somebody who does not keep this store' },
    ],
    rules: (v) => {
      const who = s.people.find((p) => p.value === v['counter']), keeps = !!who?.keeps.includes(v['store']);
      return [[yearly(v) && !who, 'counter', 'Choose who counts'], [yearly(v) && keeps, 'counter', `${who?.text} keeps this store. Choose somebody else`], [!yearly(v) && !!who?.keeper && !!v['store'] && !keeps, 'counter', `${who?.text} does not keep this store`],
        [v['kind'] === 'CYCLE' && !!store(v) && !store(v)!.due, 'store', 'Nothing here is due to be counted'], [spot(v) && !v['category'] && !words(v['bin']) && !words(v['items']), 'category', 'Choose a kind of item, a shelf or some items']];
    },
    body: (v) => ({ ...v, bin: v['bin'] ? String(v['bin']).toUpperCase() : null, items: String(v['items'] || '').split(',').map((i) => i.trim().toUpperCase()).filter(Boolean) }),
  };
}

// ---- disposal ---------------------------------------------------------------------------------------------------------------------------

const DISPOSAL_TONE: Record<string, PjTone> = { ASKED: 'pending', APPROVED: 'info', SOLD: 'info', DONE: 'done', REFUSED: 'problem', STOPPED: 'neutral' };
export const disposalTag = (x: Pick<InvDisposalRow, 'state' | 'stateText'>): { tone: PjTone; text: string } => ({ tone: DISPOSAL_TONE[x.state] || 'neutral', text: x.stateText });
const WAYS: { value: InvWay; text: string; help: string }[] = [{ value: 'AUCTION', text: 'Auction', help: 'Sold to the highest offer' }, { value: 'RECYCLER', text: 'Authorised recycler', help: 'Needed for electrical goods, batteries and anything dangerous' }, { value: 'DESTROY', text: 'Destroyed safely', help: 'Nothing is earned; a certificate is kept' }];
/** Dangerous and electrical things may not be auctioned. */
export const waysFor = (lines: { noAuction: boolean }[]) => WAYS.filter((w) => w.value !== 'AUCTION' || !lines.some((l) => l.noAuction));

export function boardAsk(x: InvDisposal, members: number): Ask {
  const yes = (v: AskValues) => v['approve'] === 'yes', sells = (v: AskValues) => yes(v) && v['way'] !== 'DESTROY', asked = x.askedAt.slice(0, 10);
  return {
    heading: x.state === 'APPROVED' ? 'The board decides again' : 'What the board decided', intro: `${x.title}. In the books it is worth ${rupees(x.bookValue)}.`, path: url('disposals', x.disposalNo, 'decide'), saveText: 'Save the decision',
    fields: [
      { key: 'approve', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: 'Approve: the city no longer needs it' }, { value: 'no', text: 'Refuse: it goes back to its shelf' }] },
      { key: 'metOn', label: 'The board met on', kind: 'date', value: dayFrom(0), min: asked, max: dayFrom(0), when: yes, missing: `Choose a day from ${dateText(asked)} to today` },
      { key: 'members', label: 'Who took part', kind: 'rows', one: 'member', when: yes, value: x.board.length ? x.board : Array.from({ length: members }, () => ({ name: '', post: '' })), cells: [{ key: 'name', label: 'Name', kind: 'text' }, { key: 'post', label: 'Post', kind: 'text' }] },
      { key: 'way', label: 'How it goes', kind: 'choice', value: x.way, when: yes, options: waysFor(x.items) },
      ...x.items.map((l): AskField => ({ key: `r${l.lineNo}`, label: `Least for ${l.name} (₹)`, kind: 'money', min: 0, value: l.reserve, when: sells, hint: `${qty(l.quantity, l.unit)}, ${rupees(l.bookValue)} in the books` })),
      { key: 'note', label: 'Note', kind: 'long', optional: true, hint: 'Say why, if it is refused' }, { key: 'papers', label: 'The signed minutes', kind: 'files', optional: true, when: yes },
    ],
    rules: (v) => [[yes(v) && (v['members'] || []).length < members, 'members', `The board has ${plural(members, 'member')}. Name each of them`], [v['approve'] === 'no' && String(v['note'] || '').trim().length < 5, 'note', 'Say why it is refused']],
    body: (v) => (yes(v) ? { approve: true, note: v['note'], metOn: v['metOn'], members: v['members'], way: v['way'], papers: v['papers'], lines: v['way'] === 'DESTROY' ? [] : x.items.map((l) => ({ lineNo: l.lineNo, reserve: v[`r${l.lineNo}`] })) } : { approve: false, note: v['note'] }),
  };
}
export function soldAsk(x: InvDisposal): Ask {
  const recycler = x.way === 'RECYCLER';
  return {
    heading: 'Record the sale', intro: recycler ? 'To a recycler with an authorisation that is still good.' : 'As it stands on the auction site.', path: url('disposals', x.disposalNo, 'sold'), saveText: 'Record it',
    fields: [
      { key: 'soldOn', label: 'Sold on', kind: 'date', value: dayFrom(0), min: x.metOn!, max: dayFrom(0), missing: `Choose a day from ${dateText(x.metOn)}, when the board met, to today` }, { key: 'saleRef', label: recycler ? 'Agreement or offer number' : 'Auction number', kind: 'text', min: 2 }, { key: 'buyer', label: recycler ? 'Recycler' : 'Buyer', kind: 'text', min: 3 },
      ...(recycler ? [{ key: 'buyerPermit', label: 'Number of its authorisation', kind: 'text' }, { key: 'permitUntil', label: 'It runs until', kind: 'date' }] as AskField[] : []),
      ...x.items.map((l): AskField => ({ key: `a${l.lineNo}`, label: `${l.name}, sold for (₹)`, kind: 'money', min: l.reserve, hint: `${qty(l.quantity, l.unit)}, not below ${rupees(l.reserve)}` })),
      { key: 'papers', label: 'Sale papers', kind: 'files', optional: true },
    ],
    rules: (v) => [[recycler && !!v['permitUntil'] && v['permitUntil'] < v['soldOn'], 'permitUntil', 'It had ended by the day of the sale']],
    body: (v) => ({ saleRef: v['saleRef'], soldOn: v['soldOn'], buyer: v['buyer'], buyerPermit: v['buyerPermit'] ?? null, permitUntil: v['permitUntil'] ?? null, papers: v['papers'], lines: x.items.map((l) => ({ lineNo: l.lineNo, amount: v[`a${l.lineNo}`] })) }),
  };
}
export function leftAsk(x: InvDisposal): Ask {
  const start = x.soldOn || x.metOn!, paid = !!num(x.amount), span = `Choose a day from ${dateText(start)} to today`;
  return {
    heading: x.way === 'DESTROY' ? 'It was destroyed' : 'It has left the store', intro: paid ? `${x.buyer} paid ${rupees(x.amount)}. The stock and the books change now.` : 'The stock and the books change now.', path: url('disposals', x.disposalNo, 'left'), saveText: 'Record it',
    fields: [
      ...(paid ? [{ key: 'paidRef', label: 'Receipt number', kind: 'text' }, { key: 'paidOn', label: 'Paid on', kind: 'date', value: dayFrom(0), min: start, max: dayFrom(0), missing: span }] as AskField[] : []),
      { key: 'leftOn', label: x.way === 'DESTROY' ? 'Destroyed on' : 'Left on', kind: 'date', value: dayFrom(0), min: start, max: dayFrom(0), missing: span }, { key: 'vehicleNo', label: 'Vehicle', kind: 'text', optional: true },
      { key: 'certificateNo', label: 'Number of the certificate', kind: 'text', optional: x.way === 'AUCTION', hint: x.way === 'AUCTION' ? undefined : 'That it was handled safely' }, { key: 'papers', label: 'Gate pass or certificate', kind: 'files', optional: true },
    ],
    rules: (v) => [[paid && !!v['paidOn'] && v['paidOn'] > v['leftOn'], 'paidOn', 'Nothing leaves before it is paid']],
  };
}

// ---- lists ------------------------------------------------------------------------------------------------------------------------------

const storeFilter = (o: InvOptions) => ({ key: 'store', label: 'Store', options: o.stores.map((s) => ({ value: s.code, text: s.name })) });
const departmentFilter = (o: InvOptions) => ({ key: 'department', label: 'Department', options: o.departments.map((d) => ({ value: d.code, text: d.name })) });
const DAYS = [{ key: 'since', label: 'From', kind: 'date' as const, options: [] }, { key: 'until', label: 'Until', kind: 'date' as const, options: [] }];
export const toolLabel = (x: Pick<InvToolRow, 'toolNo' | 'name' | 'serialNo'>) => ({ path: `t/${x.toolNo}`, name: x.name, code: x.toolNo, note: x.serialNo });

/** What will be left when the last day comes, said for one lot. */
export function wasteText(x: InvExpiryRow): string {
  if (x.over == null) return '';
  return x.over > 0 ? `About ${aboutQty(x.over, x.unit)} will be left` : 'Will be used in time';
}

/** `writeOff` and `send` are the forms the shelves use; passed in, as they live with the lists of Part A. */
export const careLists = (use: { writeOff: (x: InvStockRow) => Ask; send: (o: InvOptions, api: RegisterApi, from?: string, item?: string) => Ask; file: (hint: string) => AskField }): Record<InvCareList, (o: InvOptions, h: InvHooks) => RegisterSpec<any>> => ({
  expiry: (o, h): RegisterSpec<InvExpiryRow> => ({
    path: '/expiry', label: 'Stock with a last day', one: 'lot', many: 'lots', placeholder: 'Item, code or lot', icon: 'ri-hourglass-line', emptyHeading: 'Nothing here', emptyText: 'Lots with a last day appear here before it comes. What passes it is locked away by itself.', exports: true,
    groupKey: 'view', groups: [group('soon', 'Coming up'), group('wasted', 'More than will be used'), group('past', 'Past their last day'), group('all', 'All')], filters: [storeFilter(o)],
    id: (x) => x.id, title: (x) => x.name, stateHead: 'Time left', tag: (x) => (x.waits > 0 ? { tone: 'info', text: 'Waits for a decision' } : expiryText(x.daysLeft)!),
    columns: [
      { head: 'Item', text: (x) => x.name, noteHead: 'Lot', note: (x) => (x.lotNo ? `Lot ${x.lotNo}` : '') }, { head: 'Quantity', text: (x) => qty(x.quantity, x.unit), num: true }, { head: 'Last day', text: (x) => dateText(x.expiresOn), noteHead: 'By then', note: wasteText },
      { head: 'Used in a month', text: (x) => (x.aMonth > 0 ? aboutQty(x.aMonth, x.unit) : 'Not used lately'), num: true, from: 'lg' }, ...(can(o, 'value.view') ? [{ head: 'Worth of what is lost', text: (x: InvExpiryRow) => (num(x.overValue) ? roughly(x.overValue) : ''), num: true, from: 'md' as const }] : []),
      { head: 'Store', text: (x) => x.storeName, noteHead: 'Shelf', note: (x) => (x.bin ? `Shelf ${x.bin}` : ''), from: 'lg' },
    ],
    facts: (x) => [...fact('Quantity', qty(x.quantity, x.unit)), ...fact('Last day', dateText(x.expiresOn)), ...fact('By then', wasteText(x)), ...fact('Used in a month', x.aMonth > 0 ? aboutQty(x.aMonth, x.unit) : 'Not used lately'), ...fact('Lot', x.lotNo, true), ...fact('Store', x.storeName), ...fact('Shelf', x.bin),
      ...fact('Set apart', x.lockedFor), ...fact('Already asked to be written off', x.waits > 0 ? qty(x.waits, x.unit) : null)],
    actions: (x) => {
      const left = sum(x.quantity, -x.waits), past = (x.daysLeft ?? 0) < 0;
      return [...(x.canWork && left > 0 && (past || x.state === 'LOCKED') ? [{ text: 'Ask to write it off', ask: () => use.writeOff({ ...x, quantity: left }) }] : []), ...(x.canWork && !past && x.state === 'GOOD' && can(o, 'stock.move') && x.over ? [{ text: 'Send it where it is used', ask: () => use.send(o, h.api, x.store, x.item) }] : []),
        { text: 'Open the item', run: () => h.go(`items/${x.item}`) }];
    },
  }),

  vehicles: (o, h): RegisterSpec<InvVehicleRow> => ({
    path: '/vehicles', label: 'Vehicles and machines', one: 'vehicle', many: 'vehicles', placeholder: 'Number, name, driver or fuel card', icon: 'ri-gas-station-line', emptyHeading: 'No vehicles here', emptyText: 'Add the vehicles and machines that take fuel. Each fill is then compared with how far it ran.', exports: true,
    groupKey: 'view', groups: [group('all', 'In use'), group('odd', 'To look into'), group('stopped', 'No longer used')], filters: [departmentFilter(o)], id: (x) => x.regNo, title: (x) => x.name, tag: vehicleTag,
    columns: [
      { head: 'Vehicle', text: (x) => x.name, noteHead: 'Number', note: (x) => x.regNo }, { head: 'Use now', text: (x) => rateText(x.meter, x.perLitre) || 'Not known', noteHead: 'Against normal', note: (x) => offText(x.offPercent) },
      { head: 'Fuel in 90 days', text: (x) => (x.litres ? `${count(x.litres)} litres` : 'None'), num: true, noteHead: 'Cost', note: (x) => (num(x.amount) ? roughly(x.amount) : ''), from: 'md' }, { head: 'Ran', text: (x) => (x.run ? readingText(x.meter, x.run) : ''), num: true, from: 'lg' },
      { head: 'Last filled', text: (x) => (x.lastOn ? dateText(x.lastOn) : ''), noteHead: 'Driver', note: (x) => x.driver || '', from: 'lg' },
    ],
    facts: () => [], opens: (x) => h.go(`vehicles/${x.regNo}`), add: can(o, 'fuel.manage') ? [{ text: 'Add a vehicle', ask: () => vehicleAsk(h.api) }] : [],
  }),

  fuel: (_o, h): RegisterSpec<InvFillRow> => ({
    path: '/fuel', label: 'Fuel, fill by fill', one: 'fill', many: 'fills', placeholder: 'Vehicle, coupon, bill or driver', icon: 'ri-gas-station-line', emptyHeading: 'No fills here', emptyText: 'Fuel is recorded from the vehicle’s own page.', exports: true,
    groupKey: 'view', groups: [group('odd', 'To look into'), group('looked', 'Looked into'), group('all', 'All')], filters: [{ key: 'how', label: 'Filled by', options: [{ value: 'CARD', text: 'Fuel card' }, { value: 'COUPON', text: 'Coupon' }, { value: 'STORE', text: 'From a store' }] }, ...DAYS],
    id: (x) => x.fillNo, title: (x) => `${x.vehicle}, ${dateText(x.filledOn)}`, tag: fillTag,
    columns: [
      { head: 'Vehicle', text: (x) => x.vehicle, noteHead: 'Number', note: (x) => x.regNo }, { head: 'Filled', text: (x) => `${count(x.litres)} litres`, noteHead: 'On', note: (x) => dateText(x.filledOn) }, { head: 'What stands out', text: (x) => x.odd[0] || '', noteHead: 'Use', note: (x) => (x.odd.length ? '' : rateText(x.meter, x.perLitre)), from: 'md' },
      { head: 'By', text: (x) => x.howText, noteHead: 'Paper', note: (x) => x.couponNo || x.slipNo || '', from: 'lg' }, { head: 'Meter', text: (x) => readingText(x.meter, x.reading) || 'Not read', num: true, from: 'lg' },
    ],
    facts: () => [], opens: (x) => h.go(`vehicles/${x.regNo}`),
  }),

  workers: (o, h): RegisterSpec<InvWorkerRow> => ({
    path: '/workers', label: 'Workers', one: 'worker', many: 'workers', placeholder: 'Name, number or mobile', icon: 'ri-shield-user-line', emptyHeading: 'No workers here', emptyText: 'Add the workers who are due safety gear or a uniform, one at a time or from a file.', exports: true,
    groupKey: 'view', groups: [group('due', 'Gear is due'), group('all', 'All'), group('left', 'Left')], filters: [departmentFilter(o)], id: (x) => x.workerNo, title: (x) => x.name, tag: workerTag,
    columns: [
      { head: 'Worker', text: (x) => x.name, noteHead: 'Number', note: (x) => x.workerNo }, { head: 'Work', text: (x) => x.kindText || '', noteHead: 'Department', note: (x) => x.departmentName, from: 'md' }, { head: 'Due now', text: (x) => x.due.map((d) => `${d.name}, ${qty(d.quantity, d.unit)}`).join('; ') || 'Nothing' },
      { head: 'Next', text: (x) => (x.nextOn ? dateText(x.nextOn) : ''), from: 'lg' }, { head: 'Tools with them', text: (x) => (x.tools ? count(x.tools) : ''), num: true, from: 'lg' },
    ],
    facts: () => [], opens: (x) => h.go(`workers/${x.workerNo}`),
    add: can(o, 'workers.manage') ? [{ text: 'Add a worker', ask: () => workerAsk(o, h.api) }, { text: 'From a file', ask: () => ({ heading: 'Add workers from a file', intro: 'All the rows are checked first. If one is wrong, nobody is added and you are told which.', path: '/workers/file', saveText: 'Add them',
      fields: [use.file('A CSV file with the columns Number, Name, Department, Joined and, if you have them, Work, Ward, Mobile, Sizes. Write days as 2026-04-30')], body: (v) => ({ csv: v['csv'][0] }) }) }] : [],
  }),

  'gear-needed': (o, h) => ({
    path: '/gear/needed', label: 'Gear that falls due', one: 'item', many: 'items', placeholder: 'Item', icon: 'ri-shield-user-line', emptyHeading: 'Nothing falls due', emptyText: 'Gear appears here in the days before it is due to workers.', exports: true,
    filters: [{ key: 'days', label: 'In the next', options: [['7', '7 days'], ['60', '60 days'], ['90', '90 days'], ['180', '6 months'], ['365', '1 year']].map(([value, text]) => ({ value, text })) }],
    id: (x) => x['item'], title: (x) => x['name'], tag: (x) => (x['short'] > 0 ? { tone: 'problem', text: `${qty(x['short'], x['unit'])} short` } : { tone: 'done', text: 'Enough' }), stateHead: 'In the stores',
    columns: [{ head: 'Item', text: (x) => x['name'], noteHead: 'Code', note: (x) => x['item'] }, { head: 'Falls due', text: (x) => qty(x['needed'], x['unit']), num: true }, { head: 'To', text: (x) => plural(x['workers'], 'worker'), from: 'md' }, { head: 'Free to give', text: (x) => qty(x['free'], x['unit']), num: true, from: 'md' }],
    facts: (x) => [...fact('Falls due', qty(x['needed'], x['unit'])), ...fact('To', plural(x['workers'], 'worker')), ...fact('Free to give', qty(x['free'], x['unit']))],
    actions: (x) => [{ text: 'Open the item', run: () => h.go(`items/${x['item']}`) }, ...(x['short'] > 0 && can(o, 'buy.manage') ? [{ text: 'Buy what is short', run: () => h.go(`buy?items=${x['item']}:${x['short']}`) }] : [])],
  }),

  gear: (o, h) => ({
    path: '/gear', label: 'Gear given', one: 'entry', many: 'entries', placeholder: 'Worker, item or number', icon: 'ri-shield-user-line', emptyHeading: 'Nothing given yet', emptyText: 'Gear is given from the worker’s own page.', exports: true,
    groupKey: 'view', groups: [group('all', 'All'), group('early', 'Before it was due')], filters: DAYS, id: (x) => `${x['gearNo']}-${x['item']}`, title: (x) => `${x['name']}, ${x['worker']}`, tag: (x) => (x['earlyBecause'] ? { tone: 'pending', text: 'Before it was due' } : { tone: 'done', text: 'When due' }),
    columns: [
      { head: 'Worker', text: (x) => x['worker'], noteHead: 'Worker number', note: (x) => x['workerNo'] }, { head: 'What', text: (x) => x['name'], noteHead: 'Why early', note: (x) => x['earlyBecause'] || '' }, { head: 'Quantity', text: (x) => qty(x['quantity'], x['unit']), num: true },
      { head: 'Given on', text: (x) => dateText(x['givenOn']), noteHead: 'Due again', note: (x) => `Again on ${dateText(x['dueAgainOn'])}`, from: 'md' }, ...(can(o, 'value.view') ? [{ head: 'Worth', text: (x: Row) => rupees(x['value']), num: true, from: 'lg' as const }] : []),
    ],
    facts: () => [], opens: (x) => h.go(`workers/${x['workerNo']}`),
  }),

  tools: (o, h): RegisterSpec<InvToolRow> => ({
    path: '/tools', label: 'Tools', one: 'tool', many: 'tools', placeholder: 'Tool, number, maker’s number or worker', icon: 'ri-hammer-line', emptyHeading: 'No tools here', emptyText: 'Open an item that is used again and again, and number each piece of it.', exports: true,
    groupKey: 'view', groups: [group('all', 'All'), group('late', 'Not brought back'), group('out', 'Lent'), group('in', 'In the store'), group('repair', 'To be repaired'), group('unseen', 'Not seen for a year'), ...(can(o, 'tools.manage') ? [group('owed', 'Money to recover')] : []), group('gone', 'Gone')], filters: [storeFilter(o)],
    id: (x) => x.toolNo, title: (x) => x.name, tag: toolTag,
    columns: [
      { head: 'Tool', text: (x) => x.name, noteHead: 'Number', note: (x) => x.toolNo }, { head: 'With', text: (x) => (x.state === 'OUT' ? x.worker || '' : x.state === 'GONE' ? '' : x.storeName), noteHead: 'To be back by', note: (x) => (x.state === 'OUT' ? `Back by ${dateText(x.dueOn)}` : x.bin && x.state !== 'GONE' ? `Shelf ${x.bin}` : '') },
      { head: 'Maker’s number', text: (x) => x.serialNo || '', from: 'lg' }, { head: 'Last seen', text: (x) => (x.seenOn ? dateText(x.seenOn) : ''), from: 'md' }, ...(can(o, 'value.view') ? [{ head: 'Price', text: (x: InvToolRow) => rupees(x.price), num: true, from: 'lg' as const }] : []),
    ],
    facts: () => [], opens: (x) => h.go(`tools/${x.toolNo}`),
    add: can(o, 'tools.manage') ? [{ text: 'Print the labels', icon: 'ri-qr-code-line', run: () => h.api.get<InvPage<InvToolRow>>('/tools', { view: 'all', limit: 100 }).subscribe((p) => h.labels(p.items.map(toolLabel))) }] : [],
  }),

  counts: (o, h): RegisterSpec<InvCountRow> => ({
    path: '/counts', label: 'Counts', one: 'count', many: 'counts', placeholder: 'Number, store or what is counted', icon: 'ri-list-check-3', emptyHeading: 'No counts here', emptyText: 'Counts that are due start by themselves. The stores officer can start one at any time.', exports: true,
    groupKey: 'view', groups: [group('all', 'All'), group('open', 'To be counted'), group('settle', 'Differences to settle'), group('deciding', 'Waiting for a decision'), group('done', 'Done')],
    filters: [storeFilter(o), { key: 'kind', label: 'Kind', options: [{ value: 'YEARLY', text: 'Yearly check' }, { value: 'CYCLE', text: 'Regular count' }, { value: 'SPOT', text: 'Spot check' }] }], id: (x) => x.countNo, title: (x) => `${x.kindText}, ${x.storeName}`, tag: countTag,
    columns: [
      { head: 'Count', text: (x) => x.what, noteHead: 'Number', note: (x) => x.countNo }, { head: 'Store', text: (x) => x.storeName, noteHead: 'Kind', note: (x) => x.kindText },
      { head: 'Counted', text: (x) => `${count(x.counted)} of ${plural(x.lines, 'line')}`, num: true, progress: true, meter: (x) => (x.state === 'OPEN' && x.lines ? (100 * x.counted) / x.lines : null), from: 'md' },
      { head: 'Differences', text: (x) => (x.differences == null ? 'Shown when handed in' : x.differences ? count(x.differences) : 'None'), from: 'lg' }, { head: 'By', text: (x) => x.countedBy || x.counter || 'Whoever keeps it', noteHead: 'Finished by', note: (x) => (x.state === 'OPEN' ? `By ${dateText(x.dueOn)}` : x.countedAt ? dateText(x.countedAt) : ''), from: 'md' },
    ],
    facts: () => [], opens: (x) => h.go(`counts/${x.countNo}`), add: can(o, 'count.plan') ? [{ text: 'Start a count', ask: () => countAsk(o, h.api) }] : [],
  }),

  disposals: (o, h): RegisterSpec<InvDisposalRow> => ({
    path: '/disposals', label: 'Disposal', one: 'proposal', many: 'proposals', placeholder: 'Number, title, item or buyer', icon: 'ri-recycle-line', emptyHeading: 'Nothing here', emptyText: 'What is worn out, spoiled or no longer needed is put before the board from here.', exports: true,
    groupKey: 'view', groups: [group('all', 'All'), group('decide', 'Before the board'), group('finish', 'To be sold or taken away'), group('done', 'Gone'), group('closed', 'Refused or stopped')], filters: [{ key: 'way', label: 'How it goes', options: WAYS.map(({ value, text }) => ({ value, text })) }],
    id: (x) => x.disposalNo, title: (x) => x.title, tag: disposalTag,
    columns: [
      { head: 'What', text: (x) => x.title, noteHead: 'Number', note: (x) => x.disposalNo }, { head: 'Why', text: (x) => x.whyText, noteHead: 'How it goes', note: (x) => x.wayText, from: 'md' }, { head: 'In the books', text: (x) => rupees(x.bookValue), num: true, from: 'md' },
      { head: 'Sold for', text: (x) => (x.amount != null ? rupees(x.amount) : x.reserve ? `At least ${rupees(x.reserve)}` : ''), num: true }, { head: 'Proposed', text: (x) => dateText(x.askedAt), noteHead: 'By', note: (x) => x.askedBy, from: 'lg' },
    ],
    facts: () => [], opens: (x) => h.go(`disposals/${x.disposalNo}`), add: can(o, 'disposal.propose') ? [{ text: 'Propose a disposal', run: () => h.go('dispose') }] : [],
  }),
});
