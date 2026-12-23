import { map } from 'rxjs';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterArea, WaterAsset } from '../../../../core/models/water-network.model';
import {
  HolderChange, RoadCut, SettlementScheme, SewerScheme, SewerService, SpecialReading, TemporaryConnection, WaterHearing,
} from '../../../../core/models/water-service.model';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact, plural } from '../../../../shared/format/pj-format';
import { Ask, AskField, RegisterAction, RegisterSpec, fact } from '../../../../shared/register';
import { PjTone } from '../../../../shared/ui';
import { dateText, whenText } from '../../call-utils';
import { everyRow } from '../../network-utils';
import { todayIso } from '../../water-utils';

/** The lists of Water's connection services and what can be done with each record (SRS WTR-FR-003, 006, 007, 010, 012, 013, 019, 021). */

const at = (path: string, no: string, step = '') => `${path}/${encodeURIComponent(no)}${step}`;
const ward = (n: number | null) => (n == null ? '' : `Ward ${n}`);
const reason = (label: string, key = 'reason'): AskField => ({ key, label, kind: 'long', min: 5 });
const steps = <T>(...list: [boolean, RegisterAction<T>][]) => list.filter(([ok]) => ok).map(([, a]) => a);
export type Kind = 'sewer' | 'sewer-areas' | 'temporary' | 'holders' | 'road-cuts' | 'hearings' | 'settlement' | 'special';

export function addDays(days: number, from = new Date()): string {
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function categoryName(access: WaterAccess, code: string): string {
  return access.categories.find((c) => c.code === code)?.nameEn || code;
}

/* ---------- sewerage ---------- */

export function sewerAsk(x: Pick<SewerService, 'consumerNo' | 'consumerName' | 'sewerLineNo' | 'plotAreaSqm' | 'connectedOn' | 'state'>): Ask {
  const joined = x.state === 'CONNECTED';
  return {
    heading: joined ? `Correct the sewer record of ${x.consumerNo}` : `${x.consumerName} is joined to the sewer`, method: 'put', path: at('/sewer/services', x.consumerNo), saveText: 'Save',
    intro: joined ? undefined : 'For a house that joined before this record was kept. A new join goes through an application, which also takes the charges.',
    fields: [{ key: 'connectedOn', label: 'Day it was joined', kind: 'date', max: todayIso(), value: x.connectedOn || '' }, { key: 'sewerLineNo', label: 'Sewer line it joins', kind: 'text', optional: true, value: x.sewerLineNo || '' },
      { key: 'plotAreaSqm', label: 'Plot area (sq m)', kind: 'number', min: 1, optional: true, value: x.plotAreaSqm ?? '' }, reason('Why it is recorded or changed')],
  };
}

function sewer(can: (p: string) => boolean): RegisterSpec<SewerService> {
  return {
    path: '/sewer/services', label: 'Sewer connections', one: 'house', many: 'houses', placeholder: 'Consumer number, name or address', icon: 'ri-drop-line',
    emptyHeading: 'No sewer connections yet', emptyText: 'When a sewer area is opened, every connection inside it shows here until it is joined.',
    id: (x) => x.consumerNo, title: (x) => x.consumerName,
    tag: (x) => (x.state === 'CONNECTED' ? { tone: 'done', text: 'Joined' } : x.late ? { tone: 'problem', text: 'Late to join' } : { tone: 'pending', text: 'Not joined' }),
    groups: [{ value: 'NOT_CONNECTED', text: 'Not joined', count: (p) => p.notJoined }, { value: 'CONNECTED', text: 'Joined', count: (p) => p.joined }, { value: '', text: 'All' }],
    filters: [{ key: 'late', label: 'Time to join', options: [{ value: 'true', text: 'Past the last day' }] }],
    columns: [{ head: 'Consumer', text: (x) => x.consumerName, note: (x) => x.consumerNo }, { head: 'Address', text: (x) => x.address, note: (x) => ward(x.wardNumber) },
      { head: 'Sewer area', text: (x) => x.scheme || '–', from: 'lg' }, { head: 'Join by', text: (x) => (x.connectBy ? dateText(x.connectBy) : x.connectedOn ? `Joined ${dateText(x.connectedOn)}` : '–'), from: 'md' }],
    facts: (x) => [...fact('Consumer number', x.consumerNo, true), ...fact('Address', x.address), ...fact('Ward', x.wardNumber), { label: 'Water', value: x.kind === 'SEWER_ONLY' ? 'Has its own source' : 'From the city' }, ...fact('Sewer area', x.scheme),
      ...fact('Must join by', x.connectBy && dateText(x.connectBy)), ...fact('Joined on', x.connectedOn && dateText(x.connectedOn)), ...fact('Sewer line', x.sewerLineNo, true), ...fact('Plot area', x.plotAreaSqm && `${x.plotAreaSqm} sq m`),
      ...fact('Development charge', x.developmentCharge != null ? moneyExact(x.developmentCharge) : ''), ...fact('Sewer charge from', x.chargeFrom && dateText(x.chargeFrom))],
    actions: () => steps<SewerService>([can('sewer.manage'), { text: 'Record the join', ask: sewerAsk }]),
  };
}

function sewerAreas(can: (p: string) => boolean, access: WaterAccess, water: WaterService): RegisterSpec<SewerScheme> {
  const add = (): Ask => ({
    heading: 'Open a sewer area', saveText: 'Open it', path: '/sewer/schemes',
    intro: 'From this day the sewer is ready, every connection inside must join it, and the holders are told.',
    fields: [{ key: 'name', label: 'Name of the area', kind: 'text', min: 3 }, { key: 'commissionedOn', label: 'Day the sewer was ready', kind: 'date', max: todayIso(), value: todayIso() },
      { key: 'areaIds', label: 'Zones and DMAs', kind: 'many', optional: true, load: () => everyRow<WaterArea>(water, '/network/areas', { active: true }).pipe(map((l) => l.map((a) => ({ value: a.id, text: `${a.name} (${a.code})` })))) },
      { key: 'wardIds', label: 'Wards', kind: 'many', optional: true, options: access.wards.map((w) => ({ value: w.wardId, text: `${w.wardNumber} · ${w.wardName}` })) },
      { key: 'connectBy', label: 'Houses must join by', kind: 'date', min: todayIso(), optional: true, hint: 'The city’s usual time when left empty' },
      { key: 'chargeFrom', label: 'Sewer charge starts on', kind: 'date', optional: true, hint: 'The next bill period when left empty' }, { key: 'note', label: 'Note', kind: 'long', optional: true }],
    rules: (v) => [[!v['areaIds'].length && !v['wardIds'].length, 'areaIds', 'Choose at least one zone, DMA or ward']],
    done: (r) => `${r.schemeNo} is open. ${plural(r.connections, 'connection')} must join; the sewer charge starts on ${dateText(r.chargeFrom)}.`,
  });
  return {
    path: '/sewer/schemes', label: 'Sewer areas', one: 'area', many: 'areas', placeholder: 'Name or number', icon: 'ri-node-tree', emptyHeading: 'No sewer areas yet',
    emptyText: 'Open an area when its sewer is ready. Everyone inside is told to join, and by when.', id: (x) => x.id, title: (x) => x.name,
    tag: (x) => (x.notJoined ? { tone: 'pending', text: `${x.notJoined} to join` } : { tone: 'done', text: 'All joined' }),
    columns: [{ head: 'Area', text: (x) => x.name, note: (x) => x.schemeNo }, { head: 'Where', text: (x) => x.places.join(', '), from: 'md' }, { head: 'Ready since', text: (x) => dateText(x.commissionedOn), from: 'lg' },
      { head: 'Join by', text: (x) => dateText(x.connectBy) }, { head: 'Joined', num: true, text: (x) => `${x.joined} of ${x.joined + x.notJoined}` }],
    facts: (x) => [...fact('Number', x.schemeNo, true), ...fact('Where', x.places.join(', ')), ...fact('Sewer ready since', dateText(x.commissionedOn)), ...fact('Houses must join by', dateText(x.connectBy)), ...fact('Sewer charge from', dateText(x.chargeFrom)),
      ...fact('Joined', x.joined), ...fact('Not joined yet', x.notJoined), ...fact('Note', x.note), ...fact('Opened by', x.createdBy)],
    add: can('sewer.manage') ? [{ text: 'Open an area', ask: add }] : [],
  };
}

/* ---------- temporary connections ---------- */

export function closeTemporary(x: TemporaryConnection): Ask {
  return {
    heading: `Close ${x.consumerNo}`, danger: true, saveText: 'Close it and settle', path: at('/temporary', x.consumerNo, '/close'),
    intro: `The last bill is raised, taken from the deposit of ${moneyExact(x.deposit)}, and the rest is put up for refund.`,
    fields: [...(x.isMetered ? [{ key: 'finalReading', label: 'Last reading on the meter', kind: 'number', min: 0 } as AskField] : []), reason('Why it is closed')],
    done: (r) => `Closed. ${Number(r.refund) > 0 ? `${moneyExact(Number(r.refund))} is put up for refund` : Number(r.stillOwed) > 0 ? `${moneyExact(Number(r.stillOwed))} is still owed` : 'Nothing is owed on either side'}${r.finalBillNo ? `; the last bill is ${r.finalBillNo}` : ''}.`,
  };
}

function temporary(can: (p: string) => boolean): RegisterSpec<TemporaryConnection> {
  return {
    path: '/temporary', label: 'Temporary connections', one: 'connection', many: 'connections', placeholder: 'Consumer number, name, address or permit', icon: 'ri-time-line',
    emptyHeading: 'No temporary connections', emptyText: 'One appears here once its application is finished. Building work and events use them.', id: (x) => x.consumerNo, title: (x) => x.consumerName,
    tag: (x) => ({ tone: (x.state === 'ENDED' ? 'neutral' : x.state === 'EXPIRED' ? 'problem' : x.daysLeft <= 7 ? 'pending' : 'done') as PjTone, text: x.state === 'ACTIVE' ? (x.daysLeft === 0 ? 'Ends today' : `${plural(x.daysLeft, 'day')} left`) : x.state === 'EXPIRED' ? 'Past its end' : 'Closed' }),
    groups: [{ value: 'ACTIVE', text: 'Running', count: (p) => p.counts?.ACTIVE }, { value: 'EXPIRED', text: 'Past the end', count: (p) => p.counts?.EXPIRED }, { value: 'ENDED', text: 'Closed', count: (p) => p.counts?.ENDED }, { value: '', text: 'All' }],
    columns: [{ head: 'Holder', text: (x) => x.consumerName, note: (x) => x.consumerNo }, { head: 'For', text: (x) => x.purposeEn, note: (x) => x.permitNo }, { head: 'Address', text: (x) => x.address, note: (x) => ward(x.wardNumber), from: 'lg' },
      { head: 'Until', text: (x) => dateText(x.validTo) }, { head: 'Owed', num: true, text: (x) => moneyExact(x.due), from: 'md' }],
    facts: (x) => [...fact('Consumer number', x.consumerNo, true), ...fact('For', x.purposeEn), ...fact('Permit', x.permitNo, true), ...fact('Address', x.address), ...fact('From', dateText(x.validFrom)), ...fact('Until', dateText(x.validTo)),
      ...fact('Times extended', x.extensions || ''), { label: 'Owed', value: moneyExact(x.due) }, { label: 'Deposit held', value: moneyExact(x.deposit) }, ...fact('Last bill', x.finalBillNo, true), ...fact('Closed on', x.endedAt && whenText(x.endedAt))],
    actions: (x) => steps<TemporaryConnection>(
      [can('connection.edit') && x.state !== 'ENDED', { text: 'Give more time', ask: () => ({ heading: `More time for ${x.consumerNo}`, saveText: 'Save the new end', path: at('/temporary', x.consumerNo, '/extend'),
        fields: [{ key: 'validTo', label: 'New last day', kind: 'date', min: x.validTo > todayIso() ? addDays(1, new Date(`${x.validTo}T00:00:00`)) : todayIso(), missing: 'Choose a day after the present end' }, reason('Why more time is needed')] }) }],
      [can('connection.edit') && x.state !== 'ENDED', { text: 'Close and settle', danger: true, ask: closeTemporary }]),
  };
}

/* ---------- a property changed hands ---------- */

function holders(can: (p: string) => boolean): RegisterSpec<HolderChange> {
  const decide = (x: HolderChange, accept: boolean): Ask => ({
    heading: accept ? `Make ${x.newName} the holder` : 'Keep the present holder', danger: !accept, saveText: accept ? 'Change the holder' : 'Keep it', path: at('/holder-changes', x.id, '/decide'),
    intro: accept ? `${x.oldName} is replaced on ${x.consumerNo}. ${x.fee ? `A charge of ${moneyExact(x.fee)} is added.` : 'There is no charge.'} What is owed stays with the connection.` : undefined,
    fields: [accept ? { key: 'note', label: 'Note', kind: 'long', optional: true } : reason('Why the holder is not changed', 'note')], body: (v) => ({ accept, note: v['note'] }),
  });
  return {
    path: '/holder-changes', label: 'New holders', one: 'change', many: 'changes', placeholder: 'Consumer number, name or transfer number', icon: 'ri-user-shared-line', emptyHeading: 'No changes of holder',
    emptyText: 'When Property Tax records a new owner, the water connections of that property come here.', id: (x) => x.id, title: (x) => x.newName,
    tag: (x) => ({ WAITING: { tone: 'pending' as PjTone, text: 'To decide' }, DONE: { tone: 'done' as PjTone, text: 'Changed' }, REFUSED: { tone: 'neutral' as PjTone, text: 'Not changed' } })[x.state],
    groups: [{ value: 'WAITING', text: 'To decide', count: (p) => p.waiting }, { value: 'DONE', text: 'Changed' }, { value: 'REFUSED', text: 'Not changed' }, { value: '', text: 'All' }],
    columns: [{ head: 'New holder', text: (x) => x.newName, note: (x) => x.consumerNo }, { head: 'Present holder', text: (x) => x.oldName }, { head: 'Address', text: (x) => x.address, from: 'md' }, { head: 'From transfer', text: (x) => x.sourceNo, note: (x) => dateText(x.createdAt), from: 'lg' }],
    facts: (x) => [...fact('Consumer number', x.consumerNo, true), ...fact('Property', x.upin, true), ...fact('Address', x.address), ...fact('Before', x.oldName), ...fact('New holder', x.newName), ...fact('Mobile', x.newMobileMasked), ...fact('Transfer in Property Tax', x.sourceNo, true),
      { label: 'Charge', value: x.fee ? moneyExact(x.fee) : 'None' }, ...fact('Note', x.note), ...fact('Decided', x.decidedAt && `${whenText(x.decidedAt)}, ${x.decidedBy}`)],
    actions: (x) => steps<HolderChange>([can('connection.edit') && x.state === 'WAITING', { text: 'Change the holder', ask: (y) => decide(y, true) }], [can('connection.edit') && x.state === 'WAITING', { text: 'Keep the present one', ask: (y) => decide(y, false) }]),
  };
}

/* ---------- road cuts ---------- */

const CUT_TONE: Record<string, PjTone> = { ASKED: 'pending', GRANTED: 'info', REFUSED: 'problem', CANCELLED: 'neutral', CUT: 'pending', REPAIRED: 'info', PASSED: 'done' };

function roadCuts(can: (p: string) => boolean): RegisterSpec<RoadCut> {
  const path = '/road-cuts';
  const decide = (x: RoadCut, grant: boolean): Ask => ({
    heading: grant ? `Permit the cut of ${x.lengthM} m` : 'Refuse the road cut', danger: !grant, saveText: grant ? 'Permit it' : 'Refuse it', path: at(path, x.cutNo, '/decide'),
    fields: grant ? [{ key: 'permissionNo', label: 'Permission number', kind: 'text', hint: 'From the road’s owner', value: x.permissionNo || '' }, { key: 'validUntil', label: 'Good until', kind: 'date', min: todayIso(), optional: true, value: x.validUntil || '' }, { key: 'note', label: 'Conditions', kind: 'long', optional: true }]
      : [reason('Why it is refused', 'note')],
    body: (v) => ({ grant, permissionNo: v['permissionNo'] ?? null, validUntil: v['validUntil'] ?? null, note: v['note'] }),
  });
  const check = (x: RoadCut, passed: boolean): Ask => ({
    heading: passed ? 'The road is sound again' : 'The repair is not good enough', danger: !passed, saveText: passed ? 'Pass the repair' : 'Send it back', path: at(path, x.cutNo, '/check'),
    fields: [passed ? { key: 'note', label: 'Note', kind: 'long', optional: true } : reason('What must be done again', 'note')], body: (v) => ({ passed, note: v['note'] }),
  });
  return {
    path, label: 'Road cuts', one: 'road cut', many: 'road cuts', placeholder: 'Number, application, place or permission', icon: 'ri-road-map-line', emptyHeading: 'No road cuts', emptyText: 'When an inspection finds that the road must be opened, the permission is asked for here.',
    id: (x) => x.cutNo, title: (x) => x.place, tag: (x) => ({ tone: x.late ? 'problem' : CUT_TONE[x.state], text: x.late ? 'Repair is late' : x.stateText }),
    groups: [{ value: 'ASKED', text: 'To permit', count: (p) => p.counts?.ASKED }, { value: 'GRANTED', text: 'Permitted', count: (p) => p.counts?.GRANTED }, { value: 'CUT', text: 'To repair', count: (p) => p.counts?.CUT },
      { value: 'REPAIRED', text: 'To check', count: (p) => p.counts?.REPAIRED }, { value: '', text: 'All' }],
    filters: [{ key: 'late', label: 'Repair', options: [{ value: 'true', text: 'Past its day' }] }],
    columns: [{ head: 'Place', text: (x) => x.place, note: (x) => x.cutNo }, { head: 'Road', text: (x) => x.surfaceEn, note: (x) => `${x.lengthM} m`, from: 'md' }, { head: 'For', text: (x) => x.applicationNo || '–', from: 'lg' },
      { head: 'Repair by', text: (x) => (x.repairDueOn ? dateText(x.repairDueOn) : '–') }, { head: 'Charge', num: true, text: (x) => moneyExact(x.charge), from: 'lg' }],
    facts: (x) => [...fact('Number', x.cutNo, true), ...fact('Application', x.applicationNo, true), ...fact('Ward', x.wardNumber), ...fact('Road', x.surfaceEn), ...fact('Length', `${x.lengthM} m`), { label: 'Charge', value: moneyExact(x.charge) }, ...fact('Permission', x.permissionNo, true),
      ...fact('Good until', x.validUntil && dateText(x.validUntil)), ...fact('Note', x.decisionNote), ...fact('Opened on', x.cutOn && dateText(x.cutOn)), ...fact('Repair by', x.repairDueOn && dateText(x.repairDueOn)),
      ...fact('Repaired', x.repairedOn && `${dateText(x.repairedOn)}${x.repairedBy ? `, by ${x.repairedBy}` : ''}`), ...fact('Check', x.checkNote)],
    photo: (x) => x.repairPhoto,
    actions: (x) => steps<RoadCut>([can('roadcut.decide') && ['ASKED', 'REFUSED'].includes(x.state), { text: 'Permit it', ask: (y) => decide(y, true) }], [can('roadcut.decide') && x.state === 'ASKED', { text: 'Refuse it', danger: true, ask: (y) => decide(y, false) }],
      [can('roadcut.work') && x.state === 'CUT', { text: 'The road is repaired', ask: (y) => ({ heading: 'The road is repaired', saveText: 'Save the repair', path: at(path, y.cutNo, '/repaired'),
        fields: [{ key: 'repairedOn', label: 'Day it was repaired', kind: 'date', min: y.cutOn || undefined, max: todayIso(), value: todayIso() }, { key: 'repairedBy', label: 'Repaired by', kind: 'text', optional: true }, { key: 'proof', label: 'Photo of the repaired road', kind: 'proof', place: 'optional' }],
        body: (v) => ({ repairedOn: v['repairedOn'], repairedBy: v['repairedBy'], photoRef: v['photoRef'] }) }) }],
      [can('roadcut.decide') && x.state === 'REPAIRED', { text: 'Pass the repair', ask: (y) => check(y, true) }], [can('roadcut.decide') && x.state === 'REPAIRED', { text: 'Send it back', danger: true, ask: (y) => check(y, false) }]),
  };
}

/* ---------- show-cause notices and hearings ---------- */

const HEARING_TONE: Record<string, PjTone> = { DRAFT: 'pending', ISSUED: 'info', REPLIED: 'pending', HEARING: 'info', HEARD: 'pending', DECIDED: 'done', CANCELLED: 'neutral' };

export function hearingAsk(step: string, x: WaterHearing): Ask {
  const path = at('/hearings', x.caseNo, `/${step}`);
  const tamper = x.purpose === 'TAMPER';
  switch (step) {
    case 'issue': return { heading: 'Send the notice', saveText: 'Send it', path, fields: [], intro: `${x.consumerName} is asked to show cause within the city’s days for a reply. If it is confirmed, the penalty is ${moneyExact(x.penalty)} and the water not measured is charged at ${moneyExact(x.assessedCharge)}.` };
    case 'reply': return { heading: 'Record the reply', saveText: 'Save the reply', path, fields: [{ key: 'reply', label: 'What they answer', kind: 'long', min: 10 }, { key: 'documents', label: 'Papers', kind: 'files', optional: true }] };
    case 'schedule': return { heading: x.hearingAt ? 'Change the hearing' : 'Fix a hearing', saveText: 'Fix it and tell them', path, fields: [{ key: 'hearingAt', label: 'Day and time', kind: 'moment' }, { key: 'place', label: 'Place', kind: 'text', min: 3, value: x.hearingPlace || '' }] };
    case 'held': return { heading: 'Record the hearing', saveText: 'Save the hearing', path, body: (v) => ({ ...v, attended: v['attended'] === 'yes' }),
      fields: [{ key: 'attended', label: 'Did they come?', kind: 'choice', missing: 'Say whether they came', options: [{ value: 'yes', text: 'Yes' }, { value: 'no', text: 'No' }] }, { key: 'note', label: 'What was said', kind: 'long', min: 5 }] };
    case 'cancel': return { heading: 'Withdraw the case', danger: true, saveText: 'Withdraw it', path, fields: [reason('Why it is withdrawn')] };
    default: return {
      heading: 'Pass the order', saveText: 'Pass the order', path, intro: tamper ? undefined : 'The supply stays on until this is decided.',
      fields: [{ key: 'outcome', label: 'Decision', kind: 'choice', missing: 'Choose a decision', options: tamper
        ? [{ value: 'CONFIRMED', text: 'Confirmed', help: `Penalty ${moneyExact(x.penalty)} and ${moneyExact(x.assessedCharge)} for water not measured` }, { value: 'REDUCED', text: 'Confirmed, with less to pay' }, { value: 'DROPPED', text: 'Dropped', help: 'Nothing is charged' }]
        : [{ value: 'CONFIRMED', text: 'The disconnection goes ahead' }, { value: 'TIME_GIVEN', text: 'Time is given to pay' }] },
        { key: 'penalty', label: 'Penalty', kind: 'money', min: 0, max: x.penalty, value: x.penalty, when: (v) => v['outcome'] === 'REDUCED' }, { key: 'charge', label: 'Charge for water not measured', kind: 'money', min: 0, max: x.assessedCharge, value: x.assessedCharge, when: (v) => v['outcome'] === 'REDUCED' },
        { key: 'timeUntil', label: 'Pay by', kind: 'date', min: addDays(1), when: (v) => v['outcome'] === 'TIME_GIVEN' }, { key: 'orderText', label: 'The order, with reasons', kind: 'long', min: 10 }],
    };
  }
}

/** A tampered meter, reported from the list or from its own connection. */
export function tamperAsk(consumerNo = ''): Ask {
  return {
    heading: 'Report a tampered meter', saveText: 'Report it', path: '/hearings/tampering', intro: 'Nothing is charged yet. An officer sends a notice first, and the consumer can answer it.',
    fields: [{ key: 'consumerNo', label: 'Consumer number', kind: 'text', min: 3, value: consumerNo }, { key: 'assessedKl', label: 'Water not measured (kL)', kind: 'number', min: 0, optional: true, hint: 'Worked out from the city’s rule when left empty' },
      { key: 'grounds', label: 'What was found', kind: 'long', min: 10 }, { key: 'proof', label: 'Photo of the meter', kind: 'proof', place: 'optional' }],
  };
}

function hearings(can: (p: string) => boolean): RegisterSpec<WaterHearing> {
  const words: Record<string, string> = { issue: 'Send the notice', reply: 'Record the reply', schedule: 'Fix a hearing', held: 'Record the hearing', decide: 'Pass the order', cancel: 'Withdraw the case' };
  const order = ['issue', 'decide', 'held', 'schedule', 'reply', 'cancel'];
  return {
    path: '/hearings', label: 'Notices and hearings', one: 'case', many: 'cases', placeholder: 'Case, consumer number or name', icon: 'ri-scales-3-line', emptyHeading: 'No cases', emptyText: 'Tampered meters, and answers to a disconnection notice, are heard here before anything is decided.',
    id: (x) => x.caseNo, title: (x) => (x.purpose === 'TAMPER' ? 'Tampered meter' : 'Answer to a disconnection notice'), detail: (x) => at('/hearings', x.caseNo),
    tag: (x) => ({ tone: x.stateText.startsWith('No reply') ? 'problem' : HEARING_TONE[x.state] || 'neutral', text: x.stateText }),
    groups: [{ value: 'OPEN', text: 'Open', count: (p) => p.open }, { value: 'CLOSED', text: 'Decided' }, { value: '', text: 'All' }],
    filters: [{ key: 'purpose', label: 'About', options: [{ value: 'TAMPER', text: 'Tampered meters' }, { value: 'DISCONNECTION', text: 'Disconnection notices' }] }],
    columns: [{ head: 'Consumer', text: (x) => x.consumerName, note: (x) => x.caseNo }, { head: 'About', text: (x) => (x.purpose === 'TAMPER' ? 'Tampered meter' : 'Disconnection notice'), note: (x) => x.refNo || '' }, { head: 'Address', text: (x) => x.address, note: (x) => ward(x.wardNumber), from: 'lg' },
      { head: 'Hearing', text: (x) => (x.hearingAt ? whenText(x.hearingAt) : '–'), from: 'md' }],
    facts: (x) => [...fact('Case', x.caseNo, true), ...fact('Consumer', `${x.consumerName}, ${x.consumerNo}`), ...fact('Address', x.address), ...fact(x.purpose === 'TAMPER' ? 'Meter' : 'Notice', x.refNo, true), ...fact(x.purpose === 'TAMPER' ? 'What was found' : 'Why', x.grounds),
      ...(x.purpose === 'TAMPER' ? [{ label: 'Penalty if confirmed', value: moneyExact(x.penalty) }, { label: 'Water not measured', value: `${x.assessedKl ?? 0} kL, ${moneyExact(x.assessedCharge)}` }] : []), ...fact('Reported by', x.createdBy),
      ...fact('Notice sent', x.issuedAt && whenText(x.issuedAt)), ...fact('Reply by', x.replyBy && dateText(x.replyBy)), ...fact('Reply', x.replyText), ...fact('Papers', x.replyDocuments.length || ''), ...fact('Hearing', x.hearingAt && `${whenText(x.hearingAt)}, ${x.hearingPlace}`),
      ...fact('Came to it', x.attended == null ? '' : x.attended ? 'Yes' : 'No'), ...fact('What was said', x.hearingNote), ...fact('Decision', x.outcomeText), ...fact('Order', x.orderText), ...fact('Penalty', x.finalPenalty != null ? moneyExact(x.finalPenalty) : ''),
      ...fact('Charge', x.finalCharge != null ? moneyExact(x.finalCharge) : ''), ...fact('Time to pay until', x.timeUntil && dateText(x.timeUntil)), ...fact('Decided', x.decidedAt && `${whenText(x.decidedAt)}, ${x.decidedBy}`)],
    photo: (x) => x.photoRef,
    actions: (x) => order.filter((s) => (x.actions || []).includes(s as any)).map((s) => ({ text: s === 'schedule' && x.hearingAt ? 'Change the hearing' : words[s], danger: s === 'cancel', ask: (y: WaterHearing) => hearingAsk(s, y) })),
    add: can('hearing.report') ? [{ text: 'Report a tampered meter', ask: () => tamperAsk() }] : [],
  };
}

/* ---------- one-time settlement ---------- */

function settlement(can: (p: string) => boolean, access: WaterAccess, approvals: () => void): RegisterSpec<SettlementScheme> {
  const propose = (): Ask => ({
    heading: 'Propose a settlement scheme', saveText: 'Send for approval', path: '/settlement-schemes', intro: 'People who pay their whole due while it runs have part of the late penalty waived. The Commissioner approves it first.',
    fields: [{ key: 'name', label: 'Name', kind: 'text', min: 3 }, { key: 'orderRef', label: 'Order it is made under', kind: 'text', min: 3 }, { key: 'fromDate', label: 'First day', kind: 'date', min: todayIso(), value: todayIso() }, { key: 'toDate', label: 'Last day', kind: 'date', min: todayIso() },
      { key: 'waivePercent', label: 'Penalty waived (%)', kind: 'number', min: 1, max: 100, value: 100 }, { key: 'categories', label: 'For which connections', kind: 'many', optional: true, hint: 'Every kind when none is chosen', options: access.categories.map((c) => ({ value: c.code, text: c.nameEn })) }, reason('Why it is needed')],
    rules: (v) => [[!!v['toDate'] && v['toDate'] < v['fromDate'], 'toDate', 'Choose a last day after the first']],
  });
  return {
    path: '/settlement-schemes', label: 'Settlement schemes', one: 'scheme', many: 'schemes', placeholder: 'Name, number or order', icon: 'ri-hand-coin-line', emptyHeading: 'No settlement schemes', emptyText: 'A scheme waives part of the late penalty for those who clear their dues in time.',
    id: (x) => x.schemeNo, title: (x) => x.name, tag: (x) => ({ tone: x.running ? 'done' : x.state === 'PENDING' ? 'pending' : x.state === 'REJECTED' ? 'problem' : 'neutral', text: x.stateText }),
    columns: [{ head: 'Scheme', text: (x) => x.name, note: (x) => x.schemeNo }, { head: 'Runs', text: (x) => `${dateText(x.fromDate)} to ${dateText(x.toDate)}` }, { head: 'Penalty waived', num: true, text: (x) => `${x.waivePercent}%`, from: 'md' }, { head: 'Settled', num: true, text: (x) => String(x.settled), note: (x) => (x.settled ? `${moneyExact(x.paid)} paid` : ''), from: 'md' }],
    facts: (x) => [...fact('Number', x.schemeNo, true), ...fact('Order', x.orderRef), ...fact('Runs', `${dateText(x.fromDate)} to ${dateText(x.toDate)}`), ...fact('Penalty waived', `${x.waivePercent}%`), ...fact('For', x.categories.length ? x.categories.map((c) => categoryName(access, c)).join(', ') : 'Every kind of connection'),
      ...fact('Connections settled', String(x.settled)), { label: 'Paid', value: moneyExact(x.paid) }, { label: 'Penalty waived so far', value: moneyExact(x.waived) }, ...fact('Proposed by', x.createdBy)],
    actions: (x) => steps<SettlementScheme>([can('tariff.approve') && x.state === 'PENDING', { text: 'Decide in Approvals', run: approvals }], [can('tariff.approve') && x.state === 'APPROVED' && x.toDate >= todayIso(), { text: 'Stop the scheme', danger: true, ask: (y) => ({ heading: `Stop ${y.name}`, danger: true, saveText: 'Stop it', path: at('/settlement-schemes', y.schemeNo, '/stop'), intro: 'Those who settled already keep what was waived.', fields: [reason('Why it is stopped')] }) }]),
    add: can('settlement.propose') ? [{ text: 'Propose a scheme', ask: propose }] : [],
  };
}

/* ---------- a reading on request ---------- */

export function specialAsk(consumerNo = '', fee = 0): Ask {
  return { heading: 'Ask for a special reading', saveText: 'Ask for it', path: '/special-readings', intro: fee ? `A charge of ${moneyExact(fee)} is added to the bill.` : undefined,
    fields: [{ key: 'consumerNo', label: 'Consumer number', kind: 'text', min: 3, value: consumerNo }, { key: 'wantedOn', label: 'Wanted on', kind: 'date', min: todayIso(), value: todayIso() }, reason('Why it is wanted')] };
}

function special(can: (p: string) => boolean): RegisterSpec<SpecialReading> {
  return {
    path: '/special-readings', label: 'Special readings', one: 'request', many: 'requests', placeholder: 'Request, consumer number or name', icon: 'ri-dashboard-3-line', emptyHeading: 'No requests', emptyText: 'People ask for a reading outside the round when they move, sell or doubt a bill.',
    id: (x) => x.requestNo, title: (x) => x.consumerName, tag: (x) => (x.state === 'ASKED' ? (x.wantedOn < todayIso() ? { tone: 'problem', text: 'Late' } : { tone: 'pending', text: 'To be read' }) : x.state === 'DONE' ? { tone: 'done', text: 'Read' } : { tone: 'neutral', text: 'Cancelled' }),
    groups: [{ value: 'ASKED', text: 'To be read', count: (p) => p.waiting }, { value: 'DONE', text: 'Read' }, { value: 'CANCELLED', text: 'Cancelled' }, { value: '', text: 'All' }],
    columns: [{ head: 'Consumer', text: (x) => x.consumerName, note: (x) => x.consumerNo }, { head: 'Address', text: (x) => x.address, note: (x) => ward(x.wardNumber), from: 'md' }, { head: 'Wanted on', text: (x) => dateText(x.wantedOn) }, { head: 'Why', text: (x) => x.reason, from: 'lg' }],
    facts: (x) => [...fact('Request', x.requestNo, true), ...fact('Consumer number', x.consumerNo, true), ...fact('Address', x.address), ...fact('Why', x.reason), ...fact('Wanted on', dateText(x.wantedOn)), { label: 'Charge', value: x.fee ? moneyExact(x.fee) : 'None' }, ...fact('Asked', whenText(x.createdAt)), ...fact('Read', x.doneAt && `${whenText(x.doneAt)}, ${x.doneBy}`)],
    actions: (x) => steps<SpecialReading>([can('reading.capture') && x.state === 'ASKED', { text: 'Enter the reading', ask: (y) => ({ heading: `Read the meter of ${y.consumerNo}`, saveText: 'Save the reading', path: at('/special-readings', y.requestNo, '/done'), fields: [{ key: 'readingValue', label: 'Reading on the meter', kind: 'number', min: 0 }, { key: 'proof', label: 'Photo of the meter', kind: 'proof', place: 'optional' }] }) }],
      [can('connection.edit') && x.state === 'ASKED', { text: 'Cancel the request', danger: true, ask: (y) => ({ heading: 'Cancel the request', danger: true, saveText: 'Cancel it', path: at('/special-readings', y.requestNo, '/cancel'), fields: [reason('Why it is cancelled')] }) }]),
    add: can('application.create') ? [{ text: 'Ask for a reading', ask: () => specialAsk() }] : [],
  };
}

export function serviceSpec(kind: Kind, access: WaterAccess, water: WaterService, approvals: () => void = () => undefined): RegisterSpec<any> {
  const can = (p: string) => access.permissions.includes(p);
  switch (kind) {
    case 'sewer': return sewer(can);
    case 'sewer-areas': return sewerAreas(can, access, water);
    case 'temporary': return temporary(can);
    case 'holders': return holders(can);
    case 'road-cuts': return roadCuts(can);
    case 'hearings': return hearings(can);
    case 'settlement': return settlement(can, access, approvals);
    default: return special(can);
  }
}
