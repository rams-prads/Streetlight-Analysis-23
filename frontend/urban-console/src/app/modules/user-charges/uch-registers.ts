import { map } from 'rxjs/operators';
import { UchOptions } from '../../core/models/uch.model';
import { UchService } from '../../core/services/uch.service';
import { dateText, monthText, percent, timeText } from '../../shared/format/pj-format';
import { Ask, AskField, AskPreview, RegisterSpec, fact } from '../../shared/register';
import { pointsOfShape } from '../../shared/ui/shape-map.component';
import { committeeAsk, cancelAsk, eventAsk, passAsk, pickupAsk, policeAsk } from './uch-asks';
import { UchPaperKind } from './uch-paper';
import { CHANNEL_TEXT, billedAs, openText, unitsText, CYCLE_TEXT, GROUP_TEXT, MODE_TEXT, can, cityWhen, dayFrom, departments, ifAny, modeOptions, monthFrom, monthOptions, optionsOf, rupees, stateTag, wardFilter, wardOptions } from './uch-utils';

/** What a list can ask its page to do. */
export interface UchHooks {
  pay: (refType: string, refNo: string) => void;
  paper: (kind: UchPaperKind, no: string) => void;
  go: (key: string) => void;
  /** QR labels to print: for these parking places, or for all the city runs itself (a contractor takes the money at the gate). */
  labels: (places?: { code: string; name: string }[]) => void;
}

type Row = Record<string, any>;
const count = (key: string) => (p: any) => p.counts?.[key];
const ward = (x: Row) => (x['wardNumber'] ? `Ward ${x['wardNumber']}` : '');
const when = (v: string | null) => (v ? dateText(v) : '');
const ALL = { value: '', text: 'All' };

/** Yes or no, with what is said about it. */
function decide(heading: string, path: string, yes: string, no: string, more: AskField[] = [], intro?: string): Ask {
  return {
    heading, intro, path, saveText: 'Save the decision',
    fields: [
      { key: 'approve', label: 'Decision', kind: 'choice', options: [{ value: 'yes', text: yes }, { value: 'no', text: no }] }, ...more.map((f) => ({ ...f, when: (v: any) => v.approve === 'yes' && (!f.when || f.when(v)) })),
      { key: 'note', label: 'Note', kind: 'long', optional: true, hint: 'Say why, if it is refused' },
    ],
    rules: (v) => [[v['approve'] === 'no' && String(v['note'] || '').trim().length < 5, 'note', 'Say why it is refused']],
    // conditions are written one on a line and sent as a list
    body: (v) => ({ ...v, approve: v['approve'] === 'yes', ...(typeof v['conditions'] === 'string' ? { conditions: v['conditions'].split('\n').map((c: string) => c.trim()).filter(Boolean) } : {}) }),
  };
}

function inspectAsk(heading: string, path: string, deposit: unknown): Ask {
  return {
    heading, path, saveText: 'Save the check', intro: `The deposit held is ${rupees(deposit as any)}. What is damaged is taken from it and the rest goes back.`,
    fields: [
      { key: 'damage', label: 'Cost of the damage (₹)', kind: 'money', value: 0, min: 0 },
      { key: 'note', label: 'What was found', kind: 'long', min: 5 },
      { key: 'photos', label: 'Photos', kind: 'files', hint: 'One at least' },
    ],
  };
}

export function disputeAsk(o: UchOptions, refType: string, refNo: string): Ask {
  return {
    heading: 'Record a dispute', intro: `About ${refNo}. The amount in question is kept out of notices until it is decided.`, path: '/disputes', saveText: 'Record the dispute',
    fields: [{ key: 'workCode', label: 'What is wrong', kind: 'select', options: optionsOf(o.disputeKinds) }, { key: 'grounds', label: 'What the person says', kind: 'long', min: 10 }],
    body: (v) => ({ ...v, refType, refNo }),
  };
}

export function caseAsk(refType: string, refNo: string, about: string): Ask {
  return { heading: 'Send to the legal desk', intro: about, path: '/cases', saveText: 'Open the case', fields: [{ key: 'grounds', label: 'Why', kind: 'long', min: 10 }], body: (v) => ({ ...v, refType, refNo }) };
}

export function adjustAsk(kind: 'WRITE_OFF' | 'REFUND', refType: string, refNo: string, amount?: unknown): Ask {
  return {
    heading: kind === 'REFUND' ? 'Ask for a refund' : 'Ask for a write-off', intro: `On ${refNo}. The Commissioner approves it before anything changes.`, path: '/adjustments', saveText: 'Send to the Commissioner',
    fields: [{ key: 'amount', label: 'Amount (₹)', kind: 'money', min: 1, value: amount ?? '' }, { key: 'reason', label: 'Why', kind: 'long', min: 10 }], body: (v) => ({ ...v, kind, refType, refNo }),
  };
}

const WASTE_STATE: Record<string, string> = { FOUND: 'To register', REGISTERED: 'Registered', NOT_BULK: 'Not a big generator' };

export type UchList =
  | 'receipts' | 'accounts' | 'missed' | 'differences' | 'bulk' | 'overdue' | 'notices' | 'cases' | 'concessions' | 'disputes' | 'changes' | 'fines' | 'pickups' | 'vending' | 'orders'
  | 'bookings' | 'events' | 'committees' | 'parking' | 'tickets' | 'passes' | 'parking-fines' | 'returns' | 'leases' | 'parking-rates' | 'bills' | 'activity' | 'messages';

type Make = (o: UchOptions, api: UchService, h: UchHooks) => RegisterSpec<Row>;

const LISTS: Record<UchList, Make> = {
  receipts: (o, _api, h) => ({
    path: '/receipts', label: 'Receipts', one: 'receipt', many: 'receipts', placeholder: 'Receipt, account or name', icon: 'ri-bill-line', emptyHeading: 'No receipts yet', emptyText: 'Receipts appear here as money is taken.',
    id: (x) => x['receiptNo'], title: (x) => x['receiptNo'], tag: (x) => stateTag(x['status'], x['status'] === 'VALID' ? 'Paid' : 'Undone'),
    columns: [{ head: 'Receipt', text: (x) => x['receiptNo'], noteHead: 'For', note: (x) => x['kindText'] }, { head: 'From', text: (x) => x['payerName'] || '', noteHead: 'Number', note: (x) => x['refNo'] }, { head: 'Way', text: (x) => MODE_TEXT[x['paymentMode']] || x['paymentMode'], noteHead: 'Taken at', note: (x) => CHANNEL_TEXT[x['channel']] || '', from: 'md' },
      { head: 'Day', text: (x) => when(x['receiptDate']), from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    filters: [{ key: 'mode', label: 'Way of paying', options: modeOptions(Object.keys(MODE_TEXT)) }, { key: 'kind', label: 'For', options: [['USER', 'Waste and vending'], ['FINE', 'Fines'], ['PICKUP', 'Pickups'], ['BOOKING', 'Bookings'], ['EVENT', 'Road permits'], ['TICKET', 'Parking tickets'], ['PASS', 'Parking passes'], ['ACTION', 'Parking fines'], ['LEASE', 'Parking contractors']].map(([value, text]) => ({ value, text })) }],
    facts: (x) => [...fact('Amount', rupees(x['amount'])), ...fact('For', `${x['kindText']} ${x['refNo']}`), ...fact('From', x['payerName']), ...fact('Way of paying', MODE_TEXT[x['paymentMode']]), ...fact('Reference', x['instrumentNo'] || x['gatewayTxnId'], true), ...fact('Taken by', x['collectedBy']), ...fact('Day', when(x['receiptDate'])), ...fact('Why undone', x['statusReason'])],
    actions: (x) => [
      { text: 'See the receipt', run: () => h.paper('receipt', x['receiptNo']) },
      ...(x['status'] === 'VALID' && ['CHEQUE', 'DD'].includes(x['paymentMode']) && can(o, 'payment.return') ? [{ text: 'The bank returned it', danger: true, ask: () => ({ heading: `Cheque for ${x['receiptNo']} returned`, intro: 'The receipt is undone, the amount is owed again and the charge for a returned cheque is added.', path: `/receipts/${x['receiptNo']}/returned`, saveText: 'Undo the receipt', danger: true, fields: [{ key: 'reason', label: 'What the bank said', kind: 'text', min: 5 }] } as Ask) }] : []),
      ...(x['status'] === 'VALID' && can(o, 'adjust.ask') ? [{ text: 'Ask to cancel it', ask: () => ({ heading: `Cancel receipt ${x['receiptNo']}`, intro: 'The Commissioner approves it first.', path: '/adjustments', saveText: 'Send to the Commissioner', fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 10 }], body: (v: any) => ({ ...v, kind: 'CANCEL', refType: x['refType'], refNo: x['refNo'], receiptNo: x['receiptNo'], amount: x['amount'] }) } as Ask) }] : []),
    ],
  }),

  accounts: (o, _api, h) => ({
    path: '/users', label: 'Accounts', one: 'account', many: 'accounts', placeholder: 'Name, account, property or licence', icon: 'ri-home-gear-line', emptyHeading: 'No accounts yet', emptyText: 'Bring them in from Property Tax and Trade Licences.',
    id: (x) => x['userNo'], title: (x) => x['name'], tag: (x) => (x['status'] === 'ACTIVE' ? (Number(x['due']) > 0 ? { tone: 'pending', text: `Owes ${rupees(x['due'])}` } : { tone: 'done', text: 'Nothing owed' }) : { tone: 'neutral', text: 'Closed' }),
    columns: [{ head: 'Name', text: (x) => x['name'], noteHead: 'Account', note: (x) => x['userNo'] }, { head: 'Address', text: (x) => x['address'], noteHead: 'Ward', note: ward, from: 'md' }, { head: 'Billed as', text: (x) => x['categoryName'], noteHead: 'Size', note: (x) => x['sizeText'] }, { head: 'From', text: (x) => x['sourceText'], from: 'lg' }],
    filters: [{ key: 'grp', label: 'Kind of user', options: [...new Set(o.categories.map((c) => c.grp))].map((g) => ({ value: g, text: GROUP_TEXT[g] || g })) }, { key: 'category', label: 'Billed as', options: billedAs(o) }, wardFilter(o),
      { key: 'source', label: 'Came from', options: [['PROPERTY', 'Property Tax'], ['TRADE', 'Trade Licences'], ['VENDOR', 'Street vending'], ['OFFICE', 'Added by an officer']].map(([value, text]) => ({ value, text })) }, ],
    groupKey: 'standing', groups: [['OWES', 'Owes'], ['CLEAR', 'Nothing owed'], ['CLOSED', 'Closed'], ['ALL', 'All']].map(([value, text]) => ({ value, text, count: (p: any) => p.standings?.[value] })),
    opens: (x) => h.go(`accounts/${x['userNo']}`), facts: () => [],
    add: can(o, 'users.manage') ? [{ text: 'Add an account', ask: () => ({
      heading: 'Add an account', intro: 'For somebody who is in neither Property Tax nor Trade Licences.', path: '/users', saveText: 'Open the account',
      fields: [{ key: 'name', label: 'Name', kind: 'text', min: 2 }, { key: 'mobile', label: 'Mobile number', kind: 'mobile', optional: true }, { key: 'address', label: 'Address', kind: 'long', min: 5 }, { key: 'wardId', label: 'Ward', kind: 'select', options: wardOptions(o) }, { key: 'categoryCode', label: 'Billed as', kind: 'select', options: billedAs(o) },
        { key: 'cycle', label: 'Billed', kind: 'select', value: 'MONTHLY', options: o.cycles.map((c) => ({ value: c, text: CYCLE_TEXT[c] })) }, { key: 'startOn', label: 'Billed from', kind: 'date', value: monthFrom(0) }, { key: 'areaSqft', label: 'Built-up area (sq ft)', kind: 'number', optional: true, min: 1 }, { key: 'beds', label: 'Beds', kind: 'number', optional: true, min: 1 }, { key: 'rooms', label: 'Rooms', kind: 'number', optional: true, min: 1 }, { key: 'kgPerDay', label: 'Waste a day (kg)', kind: 'number', optional: true, min: 0.1 }],
    }) }] : [],
  }),

  missed: (o) => ({
    path: '/missed-days', label: 'Days waste was not collected', one: 'day', many: 'days', placeholder: 'Reason or account', icon: 'ri-calendar-event-line', emptyHeading: 'No days recorded', emptyText: 'When a round is missed, record it here and the next bill takes it off.',
    id: (x) => x['id'], title: (x) => when(x['missedOn']), tag: (x) => ({ tone: 'neutral', text: x['source'] === 'FILE' ? 'From a file' : 'Recorded' }),
    columns: [{ head: 'Day', text: (x) => when(x['missedOn']) }, { head: 'Where', text: (x) => (x['userNo'] ? x['name'] : ward(x)), noteHead: 'Account', note: (x) => x['userNo'] || 'The whole ward' }, { head: 'Why', text: (x) => x['reason'], from: 'md' }],
    filters: [wardFilter(o)], facts: (x) => [...fact('Day', when(x['missedOn'])), ...fact('Where', x['userNo'] ? `${x['name']}, ${x['userNo']}` : `${ward(x)}, the whole ward`), ...fact('Why', x['reason']), ...fact('Recorded by', x['recordedBy'])],
    add: can(o, 'service.record') ? [
      { text: 'Record missed days', ask: () => ({
        heading: 'Record missed days', path: '/missed-days', saveText: 'Record them', intro: 'The next bill takes these days off.',
        fields: [{ key: 'where', label: 'Where', kind: 'choice', value: 'WARD', options: [{ value: 'WARD', text: 'A whole ward' }, { value: 'ONE', text: 'One account' }] }, { key: 'wardId', label: 'Ward', kind: 'select', options: wardOptions(o), when: (v) => v['where'] === 'WARD' }, { key: 'userNo', label: 'Account number', kind: 'text', min: 3, when: (v) => v['where'] === 'ONE' },
          { key: 'fromDate', label: 'First day', kind: 'date', max: dayFrom(0), value: dayFrom(0) }, { key: 'toDate', label: 'Last day', kind: 'date', max: dayFrom(0), value: dayFrom(0) }, { key: 'reason', label: 'Why', kind: 'text', min: 3 }],
        rules: (v) => [[v['toDate'] < v['fromDate'], 'toDate', 'Choose the same day or a later one']], body: ({ where: _w, ...v }) => v,
      }) },
      { text: 'Paste a list', ask: () => ({
        heading: 'Paste a list of missed days', path: '/missed-days/file', saveText: 'Add the list', intro: 'One line for each day: the day, then the ward number or the account number, then why. For example: 2026-12-20, 14, vehicle broke down',
        fields: [{ key: 'text', label: 'The list', kind: 'long', min: 10 }],
        done: (r) => [r.message, ...(r.problems || []).slice(0, 5).map((p: any) => `Line ${p.line}: ${p.problem}`)].join(' '),
      }) },
    ] : [],
  }),

  differences: (o) => ({
    path: '/mismatches', label: 'Differences between registers', one: 'difference', many: 'differences', placeholder: 'Name, account or property', icon: 'ri-scales-3-line', emptyHeading: 'Nothing differs', emptyText: 'Rooms and beds declared to Property Tax match the licences.',
    groups: [{ value: 'OPEN', text: 'To settle', count: count('OPEN') }, { value: 'SETTLED', text: 'Settled', count: count('SETTLED') }, ALL],
    id: (x) => x['id'], title: (x) => x['user'].name, tag: (x) => stateTag(x['state'], x['state'] === 'OPEN' ? 'To settle' : 'Settled'),
    columns: [{ head: 'Place', text: (x) => x['user'].name, noteHead: 'Address', note: (x) => x['user'].address }, { head: 'What differs', text: (x) => x['kindText'] }, { head: 'Declared', text: (x) => x['declared'], from: 'md' }, { head: 'Found', text: (x) => x['found'], from: 'md' }],
    facts: (x) => [...fact('What differs', x['kindText']), ...fact('Declared', x['declared']), ...fact('Found', x['found']), ...fact('Account', x['user'].userNo), ...fact('Property', x['user'].upin), ...fact('Billed as', x['user'].categoryName), ...fact('Mobile', x['user'].mobile), ...fact('How it was settled', x['outcome']), ...fact('Settled by', x['settledBy'])],
    actions: (x) => (x['state'] === 'OPEN' && can(o, 'bulk.manage') ? [{ text: 'Settle it', ask: () => ({
      heading: `Settle the difference at ${x['user'].name}`, path: `/mismatches/${x['id']}/settle`, saveText: 'Settle it', intro: 'Correct what is billed if the visit shows it is wrong. Leave a box empty to keep it as it is.',
      fields: [{ key: 'outcome', label: 'What was found', kind: 'long', min: 5 }, { key: 'categoryCode', label: 'Billed as', kind: 'select', optional: true, options: billedAs(o) }, { key: 'rooms', label: 'Rooms', kind: 'number', optional: true, min: 1 }, { key: 'beds', label: 'Beds', kind: 'number', optional: true, min: 1 }],
    }) }] : []),
  }),

  bulk: (o) => ({
    path: '/bulk', label: 'Big generators of waste', one: 'generator', many: 'generators', placeholder: 'Name or account', icon: 'ri-recycle-line', emptyHeading: 'None here', emptyText: 'Anyone who makes a lot of waste, or has a very large building, shows up here by themselves.',
    groups: [{ value: 'FOUND', text: 'To register', count: count('FOUND') }, { value: 'CHECK', text: 'Check due', count: count('CHECK') }, { value: 'FAILING', text: 'Not following the rules', count: count('FAILING') }, { value: 'REGISTERED', text: 'Registered', count: count('REGISTERED') }, ALL],
    filters: [wardFilter(o), { key: 'hazardous', label: 'Kind of waste', options: [{ value: 'true', text: 'Hazardous only' }] }],
    id: (x) => x['userNo'], title: (x) => x['name'],
    tag: (x) => (x['waste'].complies === false ? { tone: 'problem', text: 'Not following the rules' } : stateTag(x['waste'].state, WASTE_STATE[x['waste'].state] || x['waste'].state)),
    columns: [{ head: 'Who', text: (x) => x['name'], noteHead: 'Kind', note: (x) => x['categoryName'] }, { head: 'Address', text: (x) => x['address'], noteHead: 'Ward', note: ward, from: 'md' }, { head: 'Waste a day', text: (x) => (x['waste'].dailyKg ? `${Number(x['waste'].dailyKg)} kg` : ''), num: true }, { head: 'Next check', text: (x) => when(x['waste'].checkBy || x['waste'].registerBy), from: 'lg' }],
    facts: (x) => { const w = x['waste']; return [...fact('Why it is here', w.foundWhy), ...fact('Waste a day', w.dailyKg ? `${Number(w.dailyKg)} kg` : ''), ...fact('Treated on site', w.processing === 'FULL' ? 'All of it' : w.processing === 'PART' ? `${Number(w.processedKg)} kg a day` : w.processing === 'NONE' ? 'None' : ''), ...fact('How', w.method), ...fact('Keeps waste separate', w.segregates == null ? '' : w.segregates ? 'Yes' : 'No'),
      ...fact('Kind of waste', w.wasteKind), ...fact('Hazardous', w.isHazardous ? `Authorised to ${w.operator || ''} until ${when(w.authorisedTo)}, number ${w.authorisationNo}` : ''), ...fact('Last checked', when(w.checkedOn)), ...fact('What the check said', w.checkNote), ...fact('Register by', w.state === 'FOUND' ? when(w.registerBy) : ''), ...fact('Next check by', when(w.checkBy)), ...fact('Mobile', x['mobile'])]; },
    actions: (x) => { const w = x['waste']; return can(o, 'bulk.manage') ? [
      ...(w.state === 'REGISTERED' ? [{ text: 'Record a check', ask: () => ({ heading: `Check at ${x['name']}`, path: `/users/${x['userNo']}/waste/check`, saveText: 'Save the check', fields: [{ key: 'complies', label: 'Does it follow the rules?', kind: 'choice', options: [{ value: 'yes', text: 'Yes' }, { value: 'no', text: 'No' }] }, { key: 'note', label: 'What was seen', kind: 'long', min: 5 }], body: (v: any) => ({ note: v.note, complies: v.complies === 'yes' }) } as Ask) }] : []),
      { text: w.state === 'REGISTERED' ? 'Change the details' : 'Register it', ask: () => ({
        heading: `${w.state === 'REGISTERED' ? 'Details of' : 'Register'} ${x['name']}`, method: 'put', path: `/users/${x['userNo']}/waste`, saveText: 'Save',
        fields: [{ key: 'dailyKg', label: 'Waste a day (kg)', kind: 'number', min: 0.1, value: w.dailyKg ?? '' }, { key: 'wasteKind', label: 'Kind of waste', kind: 'text', optional: true, value: w.wasteKind || '', hint: 'Food, packing, cloth, plastic' },
          { key: 'processing', label: 'Treated on site', kind: 'select', value: w.processing || '', options: [{ value: 'NONE', text: 'None' }, { value: 'PART', text: 'Part of it' }, { value: 'FULL', text: 'All of it' }] }, { key: 'processedKg', label: 'Treated a day (kg)', kind: 'number', min: 0.1, value: Number(w.processedKg) || '', when: (v) => v['processing'] === 'PART' }, { key: 'method', label: 'How it is treated', kind: 'text', optional: true, value: w.method || '', when: (v) => ['PART', 'FULL'].includes(v['processing']) },
          { key: 'segregates', label: 'Keeps wet, dry and hazardous waste separate', kind: 'tick', optional: true, value: !!w.segregates }, { key: 'isHazardous', label: 'Some of it is hazardous', kind: 'tick', optional: true, value: !!w.isHazardous },
          { key: 'authorisationNo', label: 'Pollution board authorisation', kind: 'text', value: w.authorisationNo || '', when: (v) => v['isHazardous'] }, { key: 'authorisedTo', label: 'Valid until', kind: 'date', value: w.authorisedTo || '', when: (v) => v['isHazardous'] }, { key: 'operator', label: 'Who takes it away', kind: 'text', value: w.operator || '', when: (v) => v['isHazardous'] }],
        body: (v: any) => ({ ...v, processedKg: v.processedKg ?? 0 }),
      } as Ask) },
      ...(w.state === 'FOUND' ? [{ text: 'It is not a big generator', ask: () => ({ heading: `${x['name']} is not a big generator`, path: `/users/${x['userNo']}/waste/check`, saveText: 'Take it off the list', fields: [{ key: 'note', label: 'What was seen', kind: 'long', min: 5 }], body: (v: any) => ({ note: v.note, complies: true, notBulk: true }) } as Ask) }] : []),
    ] : []; },
  }),

  overdue: (o, _api, h) => ({
    path: '/overdue', label: 'Overdue accounts', one: 'account', many: 'accounts', placeholder: 'Name or account', icon: 'ri-timer-flash-line', emptyHeading: 'Nobody is late', emptyText: 'Accounts appear here once a bill passes its last day.', groupKey: 'group',
    groups: [{ value: 'READY', text: 'Notice due', count: count('READY') }, { value: 'CASE', text: 'For the legal desk', count: count('CASE') }, { value: 'WAITING', text: 'Time to answer', count: count('WAITING') }, ALL],
    id: (x) => x['userNo'], title: (x) => x['name'], tag: (x) => (x['forCase'] ? { tone: 'problem', text: 'Past every notice' } : x['ready'] ? { tone: 'pending', text: 'Notice due' } : { tone: 'info', text: 'Time to answer' }),
    columns: [{ head: 'Who', text: (x) => x['name'], noteHead: 'Account', note: (x) => x['userNo'] }, { head: 'Owes', text: (x) => rupees(x['due']), num: true }, { head: 'Late by', text: (x) => `${x['daysLate']} days`, noteHead: 'Since', note: (x) => `since ${when(x['since'])}`, from: 'md' }, { head: 'Next', text: (x) => x['nextText'], from: 'lg' }],
    facts: (x) => [...fact('Owes', rupees(x['due'])), ...fact('Since', when(x['since'])), ...fact('Next', x['nextText']), ...fact('Last notice', x['lastSentAt'] ? when(x['lastSentAt']) : 'None yet'), ...fact('Address', x['address']), ...fact('Mobile', x['mobile'])],
    actions: (x) => [
      ...(x['ready'] && can(o, 'recovery.manage') ? [{ text: 'Send the notice', ask: () => ({ heading: `Send a notice to ${x['name']}`, intro: `${x['nextText']}. It goes by SMS and shows on their page, with ${rupees(x['due'])} to pay.`, path: '/notices', saveText: 'Send it', fields: [], body: () => ({ userNos: [x['userNo']], everyone: false }) } as Ask) }] : []),
      ...(x['forCase'] && can(o, 'recovery.manage') ? [{ text: 'Open a case', ask: () => caseAsk('USER', x['userNo'], `${x['name']} owes ${rupees(x['due'])} and has had every notice.`) }] : []),
      ...(can(o, 'payment.collect') ? [{ text: 'Take a payment', run: () => h.pay('USER', x['userNo']) }] : []), { text: 'See the account', run: () => h.go(`accounts/${x['userNo']}`) },
    ],
    add: can(o, 'recovery.manage') ? [{ text: 'Send every notice due', ask: () => ({ heading: 'Send every notice that is due', intro: 'Each account gets its next notice by SMS and on its page. Anyone with a dispute being looked at is left out.', path: '/notices', saveText: 'Send them', fields: [], body: () => ({ userNos: [], everyone: true }) }) }] : [],
  }),

  notices: (o, _api, h) => ({
    path: '/notices', label: 'Notices', one: 'notice', many: 'notices', placeholder: 'Notice, name or account', icon: 'ri-mail-send-line', emptyHeading: 'No notices yet', emptyText: 'Notices are sent from the Overdue page.',
    id: (x) => x['noticeNo'], title: (x) => x['noticeNo'], tag: (x) => ({ tone: x['answerBy'] < dayFrom(0) ? 'neutral' : 'info', text: x['stepText'] }),
    columns: [{ head: 'Notice', text: (x) => x['noticeNo'], noteHead: 'Sent on', note: (x) => when(x['sentAt']) }, { head: 'To', text: (x) => x['name'], noteHead: 'Account', note: (x) => x['userNo'] }, { head: 'Answer by', text: (x) => when(x['answerBy']), from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('To', `${x['name']}, ${x['userNo']}`), ...fact('Address', x['address']), ...fact('Amount', rupees(x['amount'])), ...fact('Sent', when(x['sentAt'])), ...fact('Answer by', when(x['answerBy']))],
    actions: (x) => [{ text: 'See the notice', run: () => h.paper('notice', x['noticeNo']) }, ...(can(o, 'users.view') ? [{ text: 'See the account', run: () => h.go(`accounts/${x['userNo']}`) }] : [])],
  }),

  cases: (o) => ({
    path: '/cases', label: 'Cases', one: 'case', many: 'cases', placeholder: 'Case, name or court number', icon: 'ri-auction-line', emptyHeading: 'No cases', emptyText: 'Dues past every notice, damage beyond a deposit and appeals are opened as cases.', detail: (x) => `/cases/${x['caseNo']}`,
    groups: [{ value: 'OPEN', text: 'Open', count: count('OPEN') }, { value: 'CLOSED', text: 'Closed', count: count('CLOSED') }, ALL], filters: [{ key: 'kind', label: 'About', options: [['DEFAULT', 'Did not pay'], ['DAMAGE', 'Damage beyond the deposit'], ['CONTRACTOR', 'Parking contractor’s dues'], ['APPEAL', 'Appeal against a decision']].map(([value, text]) => ({ value, text })) }],
    id: (x) => x['caseNo'], title: (x) => x['party'], tag: (x) => stateTag(x['state'], x['state'] === 'OPEN' ? 'Open' : x['outcomeText'] || 'Closed'),
    columns: [{ head: 'Case', text: (x) => x['caseNo'], noteHead: 'Kind', note: (x) => x['kindText'] }, { head: 'Against', text: (x) => x['party'], noteHead: 'Number', note: (x) => `${x['refText']} ${x['refNo']}` }, { head: 'Next date', text: (x) => when(x['nextDate']), from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('About', x['kindText']), ...fact('On', `${x['refText']} ${x['refNo']}`), ...fact('Amount', rupees(x['amount'])), ...fact('Owed now', x['owedNow'] == null ? '' : rupees(x['owedNow'])), ...fact('Why', x['grounds']), ...fact('Court number', x['courtRef']), ...fact('Next date', when(x['nextDate'])), ...fact('How it ended', x['outcomeText']), ...fact('Reduced by', ifAny(x['allowed'])), ...fact('The order', x['outcomeNote'])],
    actions: (x) => (x['state'] === 'OPEN' && can(o, 'recovery.manage') ? [
      { text: 'Add what happened', ask: () => ({ heading: `Case ${x['caseNo']}`, path: `/cases/${x['caseNo']}/step`, saveText: 'Save', fields: [{ key: 'courtRef', label: 'Court or lok adalat number', kind: 'text', optional: true, value: x['courtRef'] || '' }, { key: 'nextDate', label: 'Next date', kind: 'date', optional: true, value: x['nextDate'] || '' }, { key: 'note', label: 'What happened', kind: 'long', min: 5 }] }) },
      { text: 'Close the case', ask: () => ({ heading: `Close case ${x['caseNo']}`, path: `/cases/${x['caseNo']}/close`, saveText: 'Close it', fields: [{ key: 'outcome', label: 'How it ended', kind: 'choice', options: [{ value: 'RECOVERED', text: 'The money was recovered' }, { value: 'REDUCED', text: 'The order reduced it' }, { value: 'DROPPED', text: 'The order dropped it' }] }, { key: 'allowed', label: 'Reduced by (₹)', kind: 'money', min: 1, when: (v) => v['outcome'] === 'REDUCED' }, { key: 'note', label: 'The order, in short', kind: 'long', min: 5 }] }) },
    ] : []),
  }),

  concessions: (o) => ({
    path: '/concessions', label: 'Concessions', one: 'concession', many: 'concessions', placeholder: 'Name, account or proof number', icon: 'ri-hand-heart-line', emptyHeading: 'None here', emptyText: 'People ask from their own page or at the counter.', detail: (x) => `/concessions/${x['concessionNo']}`,
    groups: [{ value: 'ASKED', text: 'To decide', count: count('ASKED') }, { value: 'GIVEN', text: 'In force', count: count('GIVEN') }, { value: 'REFUSED', text: 'Refused', count: count('REFUSED') }, { value: 'ENDED', text: 'Ended', count: count('ENDED') }, ALL],
    id: (x) => x['concessionNo'], title: (x) => x['userName'], tag: (x) => stateTag(x['state'], { ASKED: 'To decide', GIVEN: 'In force', REFUSED: 'Refused', ENDED: 'Ended' }[x['state'] as string] || x['state'], x['late']),
    columns: [{ head: 'Who', text: (x) => x['userName'], noteHead: 'Account', note: (x) => x['userNo'] }, { head: 'Why', text: (x) => x['name'], noteHead: 'Proof', note: (x) => x['proofNo'] }, { head: 'Off', text: (x) => percent(Number(x['percent'])), num: true, from: 'md' }, { head: 'Decide by', text: (x) => when(x['decideBy']), from: 'md' }],
    facts: (x) => [...fact('Why', x['name']), ...fact('Off each bill', percent(Number(x['percent']))), ...fact('Proof', x['proofNo'], true), ...fact('For', `${when(x['validFrom'])} to ${when(x['validTo'])}`), ...fact('Account', `${x['userNo']}, ${x['address']}`), ...fact('Asked by', x['askedBy']), ...fact('Decide by', x['state'] === 'ASKED' ? when(x['decideBy']) : ''), ...fact('Decided by', x['decidedBy']), ...fact('Note', x['note'])],
    actions: (x) => (can(o, 'concession.decide') ? [...(x['state'] === 'ASKED' ? [{ text: 'Decide', ask: () => decide(`Concession for ${x['userName']}`, `/concessions/${x['concessionNo']}/decide`, 'Give it', 'Refuse it') }] : []), ...(x['state'] === 'GIVEN' ? [{ text: 'End it now', danger: true, ask: () => ({ heading: `End the concession for ${x['userName']}`, path: `/concessions/${x['concessionNo']}/end`, saveText: 'End it', danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] } as Ask) }] : [])] : []),
  }),

  disputes: (o, _api, h) => ({
    path: '/disputes', label: 'Disputes', one: 'dispute', many: 'disputes', placeholder: 'Dispute, account or name', icon: 'ri-feedback-line', emptyHeading: 'No disputes here', emptyText: 'A complaint about a charge comes here from the grievance desk.', detail: (x) => `/disputes/${x['disputeNo']}`,
    groups: [{ value: 'OPEN', text: 'To decide', count: count('OPEN') }, { value: 'LATE', text: 'Late', count: count('LATE') }, { value: 'DECIDED', text: 'Decided', count: count('DECIDED') }, { value: 'RETURNED', text: 'Sent back', count: count('RETURNED') }, ALL], filters: [{ key: 'work', label: 'About', options: optionsOf(o.disputeKinds) }],
    id: (x) => x['disputeNo'], title: (x) => x['about'], tag: (x) => stateTag(x['state'], x['stateText'], x['late']),
    columns: [{ head: 'Dispute', text: (x) => x['disputeNo'], noteHead: 'Complaint', note: (x) => (x['ticketNos']?.length ? `Complaint ${x['ticketNos'].join(', ')}` : '') }, { head: 'About', text: (x) => x['about'], noteHead: 'Number', note: (x) => `${x['refText']} ${x['refNo']}` }, { head: 'Answer by', text: (x) => when(x['dueAt']), from: 'md' }, { head: 'In question', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('What they say', x['grounds']), ...fact('On', `${x['refText']} ${x['refNo']}`), ...fact('Who', x['name']), ...fact('Mobile', x['mobile']), ...fact('In question', rupees(x['amount'])), ...fact('Owed now', x['owedNow'] == null ? '' : rupees(x['owedNow'])), ...fact('Complaint', x['ticketNos']?.join(', '), true), ...fact('Answer by', when(x['dueAt'])), ...fact('Decision', x['outcomeText']), ...fact('Taken off', ifAny(x['allowed'])), ...fact('Answer given', x['answer']), ...fact('Appeal', x['appealNo'])],
    actions: (x) => {
      const mine = can(o, 'dispute.decide'), live = ['OPEN', 'WORKING'].includes(x['state']);
      return [
        ...(mine && live ? [{ text: 'Decide', ask: () => ({
          heading: `Decide ${x['disputeNo']}`, intro: 'The person is told the decision and how to appeal. The complaint closes with the same answer.', path: `/disputes/${x['disputeNo']}/decide`, saveText: 'Save the decision',
          fields: [{ key: 'outcome', label: 'Decision', kind: 'choice', options: [{ value: 'CORRECT', text: 'The charge is right' }, { value: 'REDUCED', text: 'Reduce it' }, { value: 'REMOVED', text: 'Take it off' }] }, { key: 'allowed', label: 'Take off (₹)', kind: 'money', min: 1, when: (v: any) => v.outcome === 'REDUCED' }, { key: 'answer', label: 'Answer to the person', kind: 'long', min: 10 }],
        } as Ask) }] : []),
        ...(mine && x['state'] === 'OPEN' ? [{ text: 'Start looking at it', ask: () => ({ heading: `Look at ${x['disputeNo']}`, intro: 'The person sees that it is being looked at.', path: `/disputes/${x['disputeNo']}/start`, saveText: 'Start', fields: [] } as Ask) }] : []),
        ...(mine && live && x['ticketNos']?.length ? [{ text: 'Send back to grievance', ask: () => ({ heading: `Send ${x['disputeNo']} back`, intro: 'When it is not about a user charge.', path: `/disputes/${x['disputeNo']}/return`, saveText: 'Send it back', fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] } as Ask) }] : []),
        ...(x['state'] === 'DECIDED' && !x['appealNo'] && can(o, 'recovery.manage') ? [{ text: 'Record an appeal', ask: () => ({ heading: `Appeal against ${x['disputeNo']}`, intro: x['appealText'], path: `/disputes/${x['disputeNo']}/appeal`, saveText: 'Record the appeal', fields: [{ key: 'reason', label: 'What the appeal says', kind: 'long', min: 10 }] } as Ask) }] : []),
        ...(x['refType'] === 'USER' && can(o, 'users.view') ? [{ text: 'See the account', run: () => h.go(`accounts/${x['refNo']}`) }] : []),
      ];
    },
  }),

  changes: (o) => ({
    path: '/adjustments', label: 'Changes to dues', one: 'request', many: 'requests', placeholder: 'Request, account or receipt', icon: 'ri-exchange-funds-line', emptyHeading: 'None here', emptyText: 'Write-offs and refunds are asked for from an account, and cancelled receipts from the receipt.',
    groups: [{ value: 'ASKED', text: 'To decide', count: count('ASKED') }, { value: 'APPROVED', text: 'Approved', count: count('APPROVED') }, { value: 'REFUSED', text: 'Refused', count: count('REFUSED') }, ALL], filters: [{ key: 'kind', label: 'Kind', options: [['WRITE_OFF', 'Write-off'], ['REFUND', 'Refund'], ['CANCEL', 'Cancelled receipt']].map(([value, text]) => ({ value, text })) }],
    id: (x) => x['adjustmentNo'], title: (x) => `${x['kindText']}, ${x['adjustmentNo']}`, tag: (x) => stateTag(x['state'], { ASKED: 'To decide', APPROVED: 'Approved', REFUSED: 'Refused' }[x['state'] as string] || x['state']),
    columns: [{ head: 'Request', text: (x) => x['kindText'], noteHead: 'Number', note: (x) => x['adjustmentNo'] }, { head: 'On', text: (x) => x['refNo'], noteHead: 'Kind', note: (x) => x['refText'] }, { head: 'Why', text: (x) => x['reason'], from: 'lg' }, { head: 'Asked by', text: (x) => x['askedBy'], noteHead: 'Asked on', note: (x) => when(x['askedAt']), from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('Amount', rupees(x['amount'])), ...fact('On', `${x['refText']} ${x['refNo']}`), ...fact('Receipt', x['receiptNo'], true), ...fact('Why', x['reason']), ...fact('Asked by', `${x['askedBy']}, ${when(x['askedAt'])}`), ...fact('Decided by', x['decidedBy'] ? `${x['decidedBy']}, ${when(x['decidedAt'])}` : ''), ...fact('Note', x['decisionNote'])],
    actions: (x) => (x['state'] === 'ASKED' && can(o, 'adjust.approve') ? [{ text: 'Decide', ask: () => decide(`${x['kindText']} of ${rupees(x['amount'])}`, `/adjustments/${x['adjustmentNo']}/decide`, 'Approve it', 'Refuse it', [], x['reason']) }] : []),
  }),

  fines: (o, api, h) => ({
    path: '/fines', label: 'Spot fines', one: 'fine', many: 'fines', placeholder: 'Fine, name, mobile or vehicle', icon: 'ri-error-warning-line', emptyHeading: 'No fines here', emptyText: 'Fines given on the street appear here at once.', detail: (x) => `/fines/${x['fineNo']}`,
    groups: [{ value: 'DUE', text: 'To be paid', count: count('DUE') }, { value: 'ADDED', text: 'Added to dues', count: count('ADDED') }, { value: 'PAID', text: 'Paid', count: count('PAID') }, ALL], filters: [{ key: 'offence', label: 'What for', options: optionsOf(o.offences) }, wardFilter(o)],
    id: (x) => x['fineNo'], title: (x) => `${x['offence']}, ${x['fineNo']}`, tag: (x) => stateTag(x['state'], x['stateText'], x['late']), photo: (x) => x['photoRef'],
    columns: [{ head: 'Fine', text: (x) => x['fineNo'], noteHead: 'Date', note: (x) => when(x['issuedOn']) }, { head: 'What for', text: (x) => x['offence'], noteHead: 'Repeat', note: (x) => (x['times'] > 1 ? `Time ${x['times']} in a year` : '') }, { head: 'Who', text: (x) => x['name'] || x['vehicleNo'] || '', noteHead: 'Place', note: (x) => x['place'], from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('What for', x['offence']), ...fact('Amount', rupees(x['amount'])), ...fact('How many times', x['times'] > 1 ? `${x['times']} in a year` : 'First'), ...fact('Who', x['name']), ...fact('Mobile', x['mobile']), ...fact('Vehicle', x['vehicleNo'], true), ...fact('Account', x['userNo'], true), ...fact('Where', `${x['place']}${ward(x) ? `, ${ward(x)}` : ''}`), ...fact('Pay by', when(x['payBy'])), ...fact('Given by', x['issuedBy']), ...fact('Note', x['note'])],
    actions: (x) => [
      ...(x['state'] === 'DUE' && can(o, 'payment.collect', 'payment.field') ? [{ text: 'Take the payment', run: () => h.pay('FINE', x['fineNo']) }] : []),
      ...(x['state'] === 'DUE' && can(o, 'fines.issue', 'recovery.manage') ? [{ text: 'Add to an account’s dues', ask: () => ({ heading: `Add ${x['fineNo']} to an account`, intro: 'It then shows on the next bill, with the late fee and notices of that account.', path: `/fines/${x['fineNo']}/add-to-dues`, saveText: 'Add it', fields: [{ key: 'userNo', label: 'Account number', kind: 'text', min: 3, value: x['userNo'] || '' }] } as Ask) }] : []),
      ...(x['state'] === 'DUE' && can(o, 'dispute.decide', 'concession.ask') ? [{ text: 'Record a dispute', ask: () => disputeAsk(o, 'FINE', x['fineNo']) }] : []),
    ],
    add: can(o, 'fines.issue') ? [{ text: 'Give a fine', ask: () => fineAsk(o, api) }] : [],
  }),

  pickups: (o, api, h) => ({
    path: '/pickups', label: 'Pickups', one: 'pickup', many: 'pickups', placeholder: 'Pickup, name or address', icon: 'ri-truck-line', emptyHeading: 'No pickups here', emptyText: 'People ask from their own page or at the counter.',
    groups: [{ value: 'READY', text: 'To fetch', count: count('READY') }, { value: 'ASKED', text: 'To be paid', count: count('ASKED') }, { value: 'DONE', text: 'Fetched', count: count('DONE') }, { value: 'CANCELLED', text: 'Cancelled', count: count('CANCELLED') }, ALL], filters: [{ key: 'kind', label: 'What', options: optionsOf(o.pickupKinds) }, wardFilter(o)],
    id: (x) => x['pickupNo'], title: (x) => `${x['kindText']}, ${x['pickupNo']}`, tag: (x) => stateTag(x['state'], x['stateText'], x['late']), photo: (x) => x['photoRef'],
    columns: [{ head: 'Pickup', text: (x) => x['kindText'], noteHead: 'Number', note: (x) => x['pickupNo'] }, { head: 'Where', text: (x) => x['address'], noteHead: 'Ward', note: ward }, { head: 'Day', text: (x) => when(x['pickupOn']), from: 'md' }, { head: 'How much', text: (x) => unitsText(Number(x['quantity']), x['unit']), num: true, from: 'md' }, { head: 'Amount', text: (x) => rupees(x['total']), num: true, from: 'lg' }],
    facts: (x) => [...fact('What', `${x['kindText']}, ${unitsText(Number(x['quantity']), x['unit'])}`), ...fact('Day', when(x['pickupOn'])), ...fact('Who', x['name']), ...fact('Mobile', x['mobile']), ...fact('Where', x['address']), ...fact('For', x['forNo'], true), ...fact('Amount', rupees(x['total'])), ...fact('Still owed', ifAny(x['due'])), ...fact('Note', x['note']), ...fact('Fetched', x['doneAt'] ? `${when(x['doneAt'])} by ${x['vehicle']}, ${Number(x['actualQuantity'])} ${x['unit']}` : '')],
    actions: (x) => [
      ...(x['state'] === 'READY' && can(o, 'pickups.do') ? [{ text: 'Mark as fetched', ask: () => ({ heading: `Fetched: ${x['pickupNo']}`, path: `/pickups/${x['pickupNo']}/done`, saveText: 'Save', fields: [{ key: 'vehicle', label: 'Vehicle', kind: 'text', min: 2 }, { key: 'actualQuantity', label: `How much (${x['unit']})`, kind: 'number', min: 0.1, value: Number(x['quantity']) }, { key: 'photo', label: 'Photo of the place after', kind: 'proof', place: 'optional' }, { key: 'note', label: 'Note', kind: 'text', optional: true }], body: ({ latitude: _a, longitude: _b, ...v }: any) => v } as Ask) }] : []),
      ...(x['state'] === 'ASKED' && Number(x['due']) > 0 && can(o, 'payment.collect', 'payment.field') ? [{ text: 'Take the payment', run: () => h.pay('PICKUP', x['pickupNo']) }] : []),
      ...(['ASKED', 'READY'].includes(x['state']) && can(o, 'pickups.manage') ? [{ text: 'Cancel it', danger: true, ask: () => cancelAsk(`/pickups/${x['pickupNo']}/cancel`, 'the pickup', 'What was paid goes back.') }] : []),
    ],
    add: can(o, 'pickups.manage', 'payment.collect') ? [{ text: 'Ask for a pickup', ask: () => pickupAsk(o, api) }] : [],
  }),

  vending: (o, _api, h) => ({
    path: '/vending', label: 'Street vending fees', one: 'vendor', many: 'vendors', placeholder: 'Name, account or spot', icon: 'ri-store-2-line', emptyHeading: 'No vendors here', emptyText: 'Vendors with a certificate in Trade Licences appear here by themselves.', groupKey: 'how',
    groups: [{ value: 'DAILY', text: 'Pay every day', count: count('DAILY') }, { value: 'MONTHLY', text: 'Billed every month', count: count('MONTHLY') }, { value: 'OWING', text: 'Owe something', count: count('OWING') }, ALL],
    id: (x) => x['userNo'], title: (x) => x['name'], tag: (x) => (x['daily'] ? (x['paidToday'] ? { tone: 'done', text: 'Paid today' } : { tone: 'pending', text: 'Not paid today' }) : Number(x['due']) > 0 ? { tone: 'pending', text: `Owes ${rupees(x['due'])}` } : { tone: 'done', text: 'Nothing owed' }),
    columns: [{ head: 'Vendor', text: (x) => x['name'], noteHead: 'Kind', note: (x) => x['vendorKindText'] }, { head: 'Where', text: (x) => x['zoneName'] || x['address'], noteHead: 'Spot', note: (x) => (x['spotNo'] ? `Spot ${x['spotNo']}` : '') }, { head: 'Certificate until', text: (x) => when(x['validTo']), from: 'lg' }, { head: 'Fee', text: (x) => rupees(x['fee']), noteHead: 'Charged', note: (x) => (x['daily'] ? 'a day' : 'a month'), num: true }],
    facts: (x) => [...fact('Fee', x['feeWorking'] || rupees(x['fee'])), ...fact('Owes', ifAny(x['due'])), ...fact('Kind of vendor', x['vendorKindText']), ...fact('Zone', x['zoneName']), ...fact('Spot', x['spotNo']), ...fact('Certificate', x['sourceNo'], true), ...fact('Valid until', when(x['validTo'])), ...fact('Mobile', x['mobile'])],
    actions: (x) => [
      ...(x['daily'] && !x['paidToday'] && can(o, 'vending.collect') ? [{ text: `Take today’s ${rupees(x['fee'])}`, ask: () => ({ heading: `Today’s fee from ${x['name']}`, path: '/vending/today', saveText: `Take ${rupees(x['fee'])}`, fields: [{ key: 'mode', label: 'Way of paying', kind: 'choice', value: 'CASH', options: modeOptions(['CASH', 'UPI']) }, { key: 'reference', label: 'UPI reference', kind: 'text', min: 4, when: (v: any) => v.mode === 'UPI' }], body: (v: any) => ({ ...v, userNo: x['userNo'] }), done: (r: any) => r.message || `Receipt ${r.receiptNo} given.` } as Ask) }] : []),
      ...(Number(x['due']) > 0 && can(o, 'payment.collect', 'payment.field') ? [{ text: 'Take what is owed', run: () => h.pay('USER', x['userNo']) }] : []), { text: 'See the account', run: () => h.go(`accounts/${x['userNo']}`) },
    ],
  }),

  orders: (o) => ({
    path: '/orders', label: 'Work for events', one: 'job', many: 'jobs', placeholder: 'Job, event or place', icon: 'ri-tools-line', emptyHeading: 'No jobs here', emptyText: 'When a road permit is paid for, each department gets its job here.',
    groups: [{ value: 'ASKED', text: 'To do', count: count('ASKED') }, { value: 'DONE', text: 'Done', count: count('DONE') }, { value: 'CANCELLED', text: 'Cancelled', count: count('CANCELLED') }, ALL], filters: [{ key: 'department', label: 'Department', options: optionsOf(departments(o)) }],
    id: (x) => x['orderNo'], title: (x) => x['work'], tag: (x) => stateTag(x['state'], x['stateText'], x['late']),
    columns: [{ head: 'Job', text: (x) => x['work'], noteHead: 'Department', note: (x) => x['departmentText'] }, { head: 'For', text: (x) => x['title'] || x['refNo'], noteHead: 'Place', note: (x) => x['place'] }, { head: 'Do it by', text: (x) => when(x['dueOn']), from: 'md' }],
    facts: (x) => [...fact('Department', x['departmentText']), ...fact('For', x['title']), ...fact('When', x['whenText']), ...fact('Where', `${x['place'] || ''}${ward(x) ? `, ${ward(x)}` : ''}`), ...fact('Do it by', when(x['dueOn'])), ...fact('What was done', x['note']), ...fact('Done by', x['doneBy'])],
    actions: (x) => (x['state'] === 'ASKED' && can(o, 'orders.do') ? [{ text: 'Mark as done', ask: () => ({ heading: x['work'], path: `/orders/${x['orderNo']}/done`, saveText: 'Mark as done', fields: [{ key: 'note', label: 'What was done', kind: 'long', min: 3 }] }) }] : []),
  }),

  bookings: (o, _api, h) => ({
    path: '/bookings', label: 'Bookings', one: 'booking', many: 'bookings', placeholder: 'Booking, event or organiser', icon: 'ri-calendar-check-line', emptyHeading: 'No bookings here', emptyText: 'Requests come from the public; staff book from the calendar of a place.', detail: (x) => `/bookings/${x['bookingNo']}`,
    groups: [{ value: 'ASKED', text: 'To decide', count: count('ASKED') }, { value: 'CONFIRMED', text: 'To be paid', count: count('CONFIRMED') }, { value: 'COMING', text: 'Coming up', count: count('COMING') }, { value: 'CHECK', text: 'To check after', count: count('CHECK') }, { value: 'DONE', text: 'Finished', count: count('DONE') }, ALL], filters: [{ key: 'space', label: 'Place', options: o.spaces.map((s) => ({ value: s.code, text: s.name })) }],
    id: (x) => x['bookingNo'], title: (x) => x['title'], tag: (x) => stateTag(x['state'], x['stateText'], x['late']),
    columns: [{ head: 'Event', text: (x) => x['title'], noteHead: 'Booking', note: (x) => x['bookingNo'] }, { head: 'Place', text: (x) => x['spaceName'], noteHead: 'Purpose', note: (x) => x['purposeText'], from: 'md' }, { head: 'When', text: (x) => x['whenText'] }, { head: 'People', text: (x) => String(x['guests']), num: true, from: 'lg' }, { head: 'Total', text: (x) => rupees(x['total']), num: true, from: 'lg' }],
    facts: (x) => [...fact('Place', `${x['spaceName']}${x['sharePercent'] < 100 ? `, ${x['sharePercent']}% of it` : ''}`), ...fact('When', x['whenText']), ...fact('For', x['purposeText']), ...fact('People', x['guests']), ...fact('Organiser', `${x['organiser']}, ${x['mobile']}`), ...fact('Charge', rupees(x['charge'])), ...fact('Cleaning and GST', ifAny(Number(x['cleaning']) + Number(x['gst']))), ...fact('Deposit', ifAny(x['deposit'])), ...fact('Total', rupees(x['total'])), ...fact('Still owed', ifAny(x['due'])),
      ...fact('Police permission', x['policeNo'] || (x['needsPolice'] ? 'Needed, not given yet' : '')), ...fact('In the way', x['problem']), ...fact('Decide by', x['state'] === 'ASKED' ? when(x['decideBy']) : ''), ...fact('Pay by', x['state'] === 'CONFIRMED' ? when(x['payBy']) : ''), ...fact('Note', x['note']), ...fact('Found after', x['inspectionNote']), ...fact('Damage', ifAny(x['damage']))],
    actions: (x) => [
      ...(x['state'] === 'ASKED' && can(o, 'bookings.decide') ? [{ text: 'Decide', ask: () => decide(x['title'], `/bookings/${x['bookingNo']}/decide`, 'Confirm the booking', 'Refuse it', [], `${x['spaceName']}, ${x['whenText']}.${x['problem'] ? ` ${x['problem']}` : ''}`) }] : []),
      ...(x['toInspect'] && can(o, 'bookings.inspect') ? [{ text: 'Check the place', ask: () => inspectAsk(`Check after ${x['title']}`, `/bookings/${x['bookingNo']}/inspect`, x['deposit']) }] : []),
      ...(Number(x['due']) > 0 && ['CONFIRMED', 'CLOSED'].includes(x['state']) && can(o, 'payment.collect') ? [{ text: 'Take the payment', run: () => h.pay('BOOKING', x['bookingNo']) }] : []),
      ...(x['needsPolice'] && !x['policeNo'] && ['ASKED', 'CONFIRMED'].includes(x['state']) && can(o, 'spaces.manage') ? [{ text: 'Add the police permission', ask: () => policeAsk(x) }] : []),
      ...(x['canCancel'] && can(o, 'bookings.decide') ? [{ text: 'Cancel it', danger: true, ask: () => cancelAsk(`/bookings/${x['bookingNo']}/cancel`, 'the booking', x['refundPercent'] != null ? `${x['refundPercent']}% of the charge and the whole deposit go back.` : 'Nothing has been paid yet.') }] : []),
      ...(x['state'] === 'CLOSED' && Number(x['due']) > 0 && can(o, 'recovery.manage') ? [{ text: 'Open a case for the damage', ask: () => caseAsk('BOOKING', x['bookingNo'], `${rupees(x['due'])} of damage is more than the deposit.`) }] : []),
    ],
    add: can(o, 'spaces.manage') ? [{ text: 'Book from the calendar', run: () => h.go('spaces') }] : [],
  }),

  events: (o, api, h) => ({
    path: '/events', label: 'Road permits', one: 'permit', many: 'permits', placeholder: 'Permit, event, organiser or place', icon: 'ri-road-map-line', emptyHeading: 'None here', emptyText: 'Applications to use a road appear here.', detail: (x) => `/events/${x['eventNo']}`,
    groups: [{ value: 'ASKED', text: 'To decide', count: count('ASKED') }, { value: 'AGREED', text: 'To be paid', count: count('AGREED') }, { value: 'COMING', text: 'Coming up', count: count('COMING') }, { value: 'CHECK', text: 'To check after', count: count('CHECK') }, { value: 'DONE', text: 'Finished', count: count('DONE') }, ALL], filters: [{ key: 'kind', label: 'Kind', options: optionsOf(o.eventKinds) }],
    id: (x) => x['eventNo'], title: (x) => x['title'], tag: (x) => stateTag(x['state'], x['stateText'], x['late']),
    columns: [{ head: 'Event', text: (x) => x['title'], noteHead: 'Kind', note: (x) => x['kindText'] }, { head: 'Where', text: (x) => x['place'], noteHead: 'Ward', note: ward, from: 'md' }, { head: 'When', text: (x) => x['whenText'] }, { head: 'Waiting for', text: (x) => (x['state'] === 'ASKED' ? x['nocsWaiting'].join(', ') || 'Your decision' : ''), noteHead: 'Warning', note: (x) => (x['seriousClashes'] ? 'Something is in the way' : ''), from: 'lg' }],
    facts: (x) => [...fact('Kind', x['kindText']), ...fact('When', x['whenText']), ...fact('Where', `${x['place']}${ward(x) ? `, ${ward(x)}` : ''}`), ...fact('Length or size', x['lengthM'] ? `${x['lengthM']} m` : x['sizeSqm'] ? `${x['sizeSqm']} sq m` : ''), ...fact('People', x['crowd']), ...fact('Organiser', `${x['organiser']}, ${x['mobile']}`), ...fact('Committee', x['committee']?.name), ...fact('How the fee is worked out', x['working']), ...fact('Fee and deposit', rupees(x['total'])), ...fact('Still owed', ifAny(x['due'])), ...fact('Decide by', x['state'] === 'ASKED' ? when(x['decideBy']) : ''), ...fact('Note', x['note']), ...fact('Found after', x['inspectionNote']), ...fact('Damage', ifAny(x['damage']))],
    actions: (x) => {
      const waiting = (x['nocs'] || []).filter((n: any) => n.state === 'WAITING');
      return [
        ...(x['state'] === 'ASKED' && waiting.length && can(o, 'events.decide') ? [{ text: 'Record a department’s answer', ask: () => ({
          heading: 'A department’s answer', intro: x['title'], path: `/events/${x['eventNo']}/noc`, saveText: 'Save the answer',
          fields: [{ key: 'code', label: 'Department', kind: 'select', value: waiting.length === 1 ? waiting[0].code : '', options: optionsOf(waiting) }, { key: 'given', label: 'Its answer', kind: 'choice', options: [{ value: 'yes', text: 'No objection' }, { value: 'no', text: 'It objects' }] }, { key: 'no', label: 'Number on the letter', kind: 'text', min: 2, when: (v: any) => v.given === 'yes' }, { key: 'note', label: 'What it objects to', kind: 'long', min: 5, when: (v: any) => v.given === 'no' }, { key: 'files', label: 'The letter', kind: 'files', optional: true }], body: (v: any) => ({ ...v, given: v.given === 'yes' }),
        } as Ask) }] : []),
        ...(x['state'] === 'ASKED' && can(o, 'events.decide') ? [{ text: 'Decide', ask: () => decide(x['title'], `/events/${x['eventNo']}/decide`, 'Agree to it', 'Refuse it', [
          { key: 'conditions', label: 'Conditions', kind: 'long', optional: true, value: o.roadConditions.join('\n'), hint: 'One on each line' },
          ...(x['seriousClashes'] ? [{ key: 'overClashes', label: 'Agree although something is in the way', kind: 'tick', optional: true, hint: (x['clashes'] || []).filter((c: any) => c.serious).map((c: any) => c.text).join('. ') } as AskField] : [])], waiting.length ? `Still waiting for ${waiting.map((n: any) => n.name).join(', ')}.` : 'Every department has answered.') }] : []),
        ...(x['toInspect'] && can(o, 'events.inspect') ? [{ text: 'Check the road', ask: () => inspectAsk(`Check after ${x['title']}`, `/events/${x['eventNo']}/inspect`, x['deposit']) }] : []),
        ...(Number(x['due']) > 0 && ['AGREED', 'CLOSED'].includes(x['state']) && can(o, 'payment.collect') ? [{ text: 'Take the payment', run: () => h.pay('EVENT', x['eventNo']) }] : []),
        ...(['PERMITTED', 'CLOSED'].includes(x['state']) ? [{ text: 'See the permit', run: () => h.paper('permit', x['eventNo']) }] : []),
        ...(x['canCancel'] && can(o, 'events.decide') ? [{ text: 'Cancel it', danger: true, ask: () => cancelAsk(`/events/${x['eventNo']}/cancel`, 'the permit', 'The deposit goes back, and each department is told.') }] : []),
        ...(x['state'] === 'CLOSED' && Number(x['due']) > 0 && can(o, 'recovery.manage') ? [{ text: 'Open a case for the damage', ask: () => caseAsk('EVENT', x['eventNo'], `${rupees(x['due'])} of damage is more than the deposit.`) }] : []),
      ];
    },
    add: can(o, 'events.decide') ? [{ text: 'Apply for someone', ask: () => eventAsk(o, api) }] : [],
  }),

  committees: (o) => ({
    path: '/committees', label: 'Festival committees', one: 'committee', many: 'committees', placeholder: 'Committee, contact or place', icon: 'ri-team-line', emptyHeading: 'None here', emptyText: 'A committee that uses the same place every year can hold a standing permit.', detail: (x) => `/committees/${x['permitNo']}`,
    groups: [{ value: 'ASKED', text: 'Site to check', count: count('ASKED') }, { value: 'GIVEN', text: 'In force', count: count('GIVEN') }, { value: 'DONE', text: 'Refused or ended', count: count('DONE') }, ALL],
    id: (x) => x['permitNo'], title: (x) => x['name'], tag: (x) => stateTag(x['state'], x['stateText']),
    columns: [{ head: 'Committee', text: (x) => x['name'], noteHead: 'Permit', note: (x) => x['permitNo'] }, { head: 'Holds', text: (x) => x['kindText'], from: 'md' }, { head: 'Where', text: (x) => x['place'], noteHead: 'Ward', note: ward }, { head: 'Until', text: (x) => when(x['validTo']), from: 'md' }],
    facts: (x) => [...fact('Holds', x['kindText']), ...fact('Where', `${x['place']}${ward(x) ? `, ${ward(x)}` : ''}`), ...fact('Contact', `${x['contact']}, ${x['mobile']}`), ...fact('For', `${x['years']} years`), ...fact('In force', x['validFrom'] ? `${when(x['validFrom'])} to ${when(x['validTo'])}` : ''), ...fact('Site checked', when(x['siteCheckedOn'])), ...fact('Note', x['note'])],
    actions: (x) => (x['state'] === 'ASKED' && can(o, 'events.decide') ? [{ text: 'Decide', ask: () => decide(x['name'], `/committees/${x['permitNo']}/decide`, 'Give the standing permit', 'Refuse it', [{ key: 'siteCheckedOn', label: 'Day the site was checked', kind: 'date', max: dayFrom(0), value: dayFrom(0) }]) }] : []),
    add: can(o, 'events.decide') ? [{ text: 'Apply for a committee', ask: () => committeeAsk(o) }] : [],
  }),

  parking: (o, _api, h) => ({
    path: '/parking/places', label: 'Parking places', one: 'place', many: 'places', placeholder: 'Name, code or road', icon: 'ri-parking-line', emptyHeading: 'No parking places yet', emptyText: 'Add the first with its bays and its place on the map.', groupKey: 'runBy',
    groups: [ALL, { value: 'CITY', text: 'Run by the city', count: count('CITY') }, { value: 'CONTRACTOR', text: 'Run by contractors', count: count('CONTRACTOR') }], filters: [{ key: 'zone', label: 'Zone', options: optionsOf(o.parkingZones) }, { key: 'kind', label: 'Kind', options: optionsOf(o.parkingKinds) }],
    id: (x) => x['code'], title: (x) => x['name'], tag: (x) => (!x['isActive'] ? { tone: 'neutral', text: 'Not in use' } : x['runBy'] !== 'CITY' ? { tone: 'neutral', text: 'Counted by the contractor' } : x['insideAll'] >= x['allBays'] ? { tone: 'problem', text: 'Full' } : { tone: x['insideAll'] / x['allBays'] > 0.85 ? 'pending' : 'done', text: `${x['allBays'] - x['insideAll']} free` }),
    columns: [{ head: 'Place', text: (x) => x['name'], noteHead: 'Kind', note: (x) => x['kindText'] }, { head: 'Zone', text: (x) => x['zoneName'], noteHead: 'Ward', note: ward, from: 'md' }, { head: 'Bays taken', text: (x) => (x['runBy'] === 'CITY' ? `${x['insideAll']} of ${x['allBays']}` : `${x['allBays']} bays`), num: true, meter: (x) => (x['runBy'] === 'CITY' ? (x['insideAll'] / Math.max(1, x['allBays'])) * 100 : null) }, { head: 'Run by', text: (x) => x['contractor'] || 'The city', from: 'lg' }],
    facts: (x) => [...fact('Bays', x['bays'].map((b: any) => (x['runBy'] === 'CITY' ? `${b.name}: ${b.inside} of ${b.bays} taken` : `${b.name}: ${b.bays}`)).join(', ')), ...fact('First hour', x['bays'].filter((b: any) => b.firstHour != null).map((b: any) => `${b.name} ${rupees(b.firstHour)}`).join(', ')), ...fact('Open', openText(x['opens'], x['closes'])), ...fact('Zone', x['zoneName']), ...fact('Residents’ permits', x['residents'] ? 'Yes' : 'No'), ...fact('Run by', x['contractor'] ? `${x['contractor']}, ${x['contractorMobile'] || ''}` : 'The city'), ...fact('Lease', x['leaseNo'] ? `${x['leaseNo']} until ${when(x['leaseTo'])}` : ''), ...fact('Pays the city', x['sharePercent'] ? `${Number(x['sharePercent'])}% of what is collected` : x['leaseMonth'] ? `${rupees(x['leaseMonth'])} a month` : '')],
    actions: (x) => [...(can(o, 'parking.attend') ? [{ text: 'Park a vehicle here', run: () => h.go(`attend?place=${x['code']}`) }] : []), ...(can(o, 'parking.manage') ? [{ text: 'Change the details', ask: () => parkPlaceAsk(o, x) }, ...(x['runBy'] === 'CITY' ? [{ text: 'Print its QR label', run: () => h.labels([x as any]) }] : [])] : [])],
    add: can(o, 'parking.manage') ? [{ text: 'Add a parking place', ask: () => parkPlaceAsk(o) }, { text: 'QR labels', run: () => h.labels() }] : [],
  }),

  tickets: (o, _api, h) => ({
    path: '/parking/tickets', label: 'Parking tickets', one: 'ticket', many: 'tickets', placeholder: 'Vehicle or ticket number', icon: 'ri-coupon-3-line', emptyHeading: 'No vehicles here', emptyText: 'Tickets appear as vehicles come in.', detail: (x) => `/parking/tickets/${x['ticketNo']}`,
    groups: [{ value: 'IN', text: 'Inside', count: count('IN') }, { value: 'OVER', text: 'Over their time', count: count('OVER') }, { value: 'OUT', text: 'Left', count: count('OUT') }, ALL],
    id: (x) => x['ticketNo'], title: (x) => x['vehicleNo'], tag: (x) => (x['overstayed'] ? { tone: 'problem', text: 'Over its time' } : x['state'] === 'IN' ? { tone: 'info', text: 'Inside' } : { tone: 'neutral', text: 'Left' }),
    columns: [{ head: 'Vehicle', text: (x) => x['vehicleNo'], noteHead: 'Kind of vehicle', note: (x) => x['className'] }, { head: 'Where', text: (x) => x['placeName'] }, { head: 'Came in', text: (x) => cityWhen(x['enteredAt']), from: 'md' }, { head: 'Paid until', text: (x) => (x['passNo'] ? 'On a pass' : cityWhen(x['paidUntil'])), from: 'md' }, { head: 'Charge', text: (x) => rupees(x['charge']), num: true, from: 'lg' }],
    facts: (x) => [...fact('Where', x['placeName']), ...fact('Came in', cityWhen(x['enteredAt'])), ...fact('Paid until', cityWhen(x['paidUntil'])), ...fact('Pass', x['passNo'], true), ...fact('Left', cityWhen(x['leftAt'])), ...fact('How the charge is worked out', x['working']), ...fact('Charge', rupees(x['charge'])), ...fact('More to pay on leaving', ifAny(x['toLeave'])), ...fact('Mobile', x['mobile']), ...fact('Ticket', x['ticketNo'], true), ...fact('Given by', x['takenBy'])],
    actions: (x) => (x['state'] === 'IN' ? [...(can(o, 'parking.attend') ? [{ text: 'Let it out', run: () => h.go(`attend?out=${x['ticketNo']}`) }] : []), ...(x['overstayed'] && can(o, 'parking.enforce') ? [{ text: 'Fine or tow it', ask: () => actionAsk(o, x) }] : [])] : []),
  }),

  passes: (o, api, h) => ({
    path: '/parking/passes', label: 'Parking passes', one: 'pass', many: 'passes', placeholder: 'Vehicle, name or pass number', icon: 'ri-vip-crown-line', emptyHeading: 'No passes here', emptyText: 'Passes are bought online or at the counter.', detail: (x) => `/parking/passes/${x['passNo']}`,
    groups: [{ value: 'ASKED', text: 'To decide', count: count('ASKED') }, { value: 'TO_PAY', text: 'To be paid', count: count('TO_PAY') }, { value: 'ACTIVE', text: 'In force', count: count('ACTIVE') }, { value: 'ENDED', text: 'Ended', count: count('ENDED') }, ALL], filters: [{ key: 'kind', label: 'Kind', options: [['MONTH', 'Monthly'], ['YEAR', 'Yearly'], ['RESIDENT', 'Resident’s permit']].map(([value, text]) => ({ value, text })) }],
    id: (x) => x['passNo'], title: (x) => `${x['vehicleNo']}, ${x['kindText'].toLowerCase()}`, tag: (x) => (x['state'] === 'ACTIVE' && x['validTo'] < dayFrom(0) ? { tone: 'neutral', text: 'Ended' } : stateTag(x['state'], x['stateText'])),
    columns: [{ head: 'Vehicle', text: (x) => x['vehicleNo'], noteHead: 'Kind of vehicle', note: (x) => x['className'] }, { head: 'Pass', text: (x) => x['kindText'], noteHead: 'Number', note: (x) => x['passNo'] }, { head: 'Where', text: (x) => x['placeName'], from: 'md' }, { head: 'Until', text: (x) => when(x['validTo']), from: 'md' }, { head: 'Amount', text: (x) => rupees(x['total']), num: true, from: 'lg' }],
    facts: (x) => [...fact('Where', x['placeName']), ...fact('Name', x['holder']), ...fact('Mobile', x['mobile']), ...fact('Property', x['upin'], true), ...fact('In force', `${when(x['validFrom'])} to ${when(x['validTo'])}`), ...fact('Amount', rupees(x['total'])), ...fact('Still owed', ifAny(x['due'])), ...fact('Note', x['note'])],
    actions: (x) => [
      ...(x['state'] === 'ASKED' && can(o, 'parking.manage') ? [{ text: 'Decide', ask: () => decide(`Resident’s permit for ${x['vehicleNo']}`, `/parking/passes/${x['passNo']}/decide`, 'Give the permit', 'Refuse it') }] : []),
      ...(x['state'] === 'TO_PAY' && can(o, 'payment.collect') ? [{ text: 'Take the payment', run: () => h.pay('PASS', x['passNo']) }] : []),
      ...(['TO_PAY', 'ACTIVE'].includes(x['state']) && can(o, 'parking.manage') ? [{ text: 'Cancel it', danger: true, ask: () => cancelAsk(`/parking/passes/${x['passNo']}/cancel`, 'the pass', 'Whole months not used are paid back.') }] : []),
    ],
    add: can(o, 'parking.manage', 'payment.collect') ? [{ text: 'Give a pass', ask: () => passAsk(o, api) }] : [],
  }),

  'parking-fines': (o, _api, h) => ({
    path: '/parking/actions', label: 'Parking fines, clamps and towing', one: 'action', many: 'actions', placeholder: 'Vehicle or number', icon: 'ri-alarm-warning-line', emptyHeading: 'None here', emptyText: 'Vehicles fined, clamped or towed appear here.',
    groups: [{ value: 'DUE', text: 'To be paid', count: count('DUE') }, { value: 'RELEASE', text: 'To give back', count: count('RELEASE') }, { value: 'DONE', text: 'Finished', count: count('DONE') }, ALL], filters: [{ key: 'kind', label: 'What was done', options: [['FINE', 'Fined'], ['CLAMP', 'Clamped'], ['TOW', 'Towed']].map(([value, text]) => ({ value, text })) }],
    id: (x) => x['actionNo'], title: (x) => `${x['vehicleNo']}, ${x['kindText'].toLowerCase()}`, tag: (x) => (x['canRelease'] ? { tone: 'pending', text: 'To give back' } : stateTag(x['state'], x['stateText'])), photo: (x) => x['photoRef'],
    columns: [{ head: 'Vehicle', text: (x) => x['vehicleNo'], noteHead: 'Kind of vehicle', note: (x) => x['className'] }, { head: 'What was done', text: (x) => x['kindText'], noteHead: 'Reason', note: (x) => x['reason'] }, { head: 'Where', text: (x) => x['place'], from: 'md' }, { head: 'Amount', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('Why', x['reason']), ...fact('Amount', rupees(x['amount'])), ...fact('Where', `${x['place']}${ward(x) ? `, ${ward(x)}` : ''}`), ...fact('Number', x['actionNo'], true), ...fact('Told to the police', x['policeRef'], true), ...fact('Kept at', x['keptAt']), ...fact('Done by', `${x['doneBy']}, ${when(x['doneAt'])}`), ...fact('Given back', x['releasedAt'] ? `${when(x['releasedAt'])} by ${x['releasedBy']}` : '')],
    actions: (x) => [
      ...(x['state'] === 'DUE' && can(o, 'payment.collect', 'payment.field') ? [{ text: 'Take the payment', run: () => h.pay('ACTION', x['actionNo']) }] : []),
      ...(x['canRelease'] && can(o, 'parking.enforce') ? [{ text: 'Give the vehicle back', ask: () => ({ heading: `Give back ${x['vehicleNo']}`, intro: 'Check the owner’s registration certificate and licence first.', path: `/parking/actions/${x['actionNo']}/release`, saveText: 'Given back', fields: [] } as Ask) }] : []),
      ...(x['state'] === 'DUE' && can(o, 'dispute.decide', 'concession.ask') ? [{ text: 'Record a dispute', ask: () => disputeAsk(o, 'ACTION', x['actionNo']) }] : []),
    ],
    add: can(o, 'parking.enforce') ? [{ text: 'Fine, clamp or tow', ask: () => actionAsk(o) }] : [],
  }),

  returns: (o, api) => ({
    path: '/parking/returns', label: 'Contractors’ daily returns', one: 'day', many: 'days', placeholder: 'Place or contractor', icon: 'ri-file-list-3-line', emptyHeading: 'Nothing sent yet', emptyText: 'Contractors send each day’s vehicles and money here.',
    filters: [{ key: 'month', label: 'Month', options: monthOptions(0, -11, true) }], id: (x) => x['id'], title: (x) => `${x['placeName']}, ${when(x['returnDate'])}`, tag: () => ({ tone: 'done', text: 'Sent' }),
    columns: [{ head: 'Day', text: (x) => when(x['returnDate']) }, { head: 'Place', text: (x) => x['placeName'], noteHead: 'Contractor', note: (x) => x['contractor'] }, { head: 'Vehicles', text: (x) => String(x['vehicles']), num: true }, { head: 'Collected', text: (x) => rupees(x['amount']), num: true }],
    facts: (x) => [...fact('Place', x['placeName']), ...fact('Contractor', x['contractor']), ...fact('Vehicles', x['vehicles']), ...fact('Collected', rupees(x['amount'])), ...fact('Sent', `${when(x['sentAt'])} by ${x['sentBy']}`)],
    add: can(o, 'parking.contract', 'parking.manage') ? [{ text: 'Send a day’s return', ask: () => returnAsk(api) }] : [],
  }),

  leases: (o, _api, h) => ({
    path: '/parking/lease-months', label: 'Contractors’ monthly bills', one: 'bill', many: 'bills', placeholder: 'Place, contractor or bill', icon: 'ri-contract-line', emptyHeading: 'No months closed yet', emptyText: 'Close a month to raise what the contractor owes the city.',
    filters: [{ key: 'month', label: 'Month', options: monthOptions(0, -11, true) }], id: (x) => x['leaseBillNo'], title: (x) => `${x['placeName']}, ${monthText(`${x['month']}-01`)}`, tag: (x) => (Number(x['due']) > 0 ? stateTag('DUE', `Owes ${rupees(x['due'])}`, x['late']) : { tone: 'done', text: 'Paid' }),
    columns: [{ head: 'Place', text: (x) => x['placeName'], noteHead: 'Contractor', note: (x) => x['contractor'] }, { head: 'Month', text: (x) => monthText(`${x['month']}-01`) }, { head: 'Days reported', text: (x) => `${x['daysReported']} of ${x['daysOpen']}`, num: true, from: 'lg' }, { head: 'Collected', text: (x) => rupees(x['collected']), num: true, from: 'md' }, { head: 'Owed to the city', text: (x) => rupees(x['total']), num: true }],
    facts: (x) => [...fact('Bill', x['leaseBillNo'], true), ...fact('Vehicles', x['vehicles']), ...fact('Collected', rupees(x['collected'])), ...fact('Days reported', `${x['daysReported']} of ${x['daysOpen']}`), ...fact('Owed', rupees(x['owed'])), ...fact('GST', ifAny(x['gst'])), ...fact('Total', rupees(x['total'])), ...fact('Still to pay', ifAny(x['due'])), ...fact('Pay by', when(x['dueDate']))],
    actions: (x) => (Number(x['due']) > 0 ? [...(can(o, 'payment.collect', 'parking.contract') ? [{ text: can(o, 'parking.contract') && !can(o, 'payment.collect') ? 'Pay it now' : 'Take the payment', run: () => h.pay('LEASE', x['leaseBillNo']) }] : []), ...(x['late'] && can(o, 'recovery.manage') ? [{ text: 'Open a case', ask: () => caseAsk('LEASE', x['leaseBillNo'], `${x['contractor']} owes ${rupees(x['due'])}.`) }] : [])] : []),
  }),

  'parking-rates': (o) => ({
    path: '/parking/rates', label: 'Parking prices', one: 'price', many: 'prices', placeholder: 'Vehicle or resolution', icon: 'ri-price-tag-3-line', emptyHeading: 'No prices yet', emptyText: 'Add a price for each zone and kind of vehicle.', filters: [{ key: 'zone', label: 'Zone', options: optionsOf(o.parkingZones) }],
    id: (x) => x['id'], title: (x) => `${x['className']}, ${x['zoneName']}`, tag: (x) => (x['state'] === 'NOW' ? { tone: 'done', text: 'In force' } : x['state'] === 'COMING' ? { tone: 'info', text: `From ${when(x['effectiveFrom'])}` } : { tone: 'neutral', text: 'Past' }),
    columns: [{ head: 'Vehicle', text: (x) => x['className'], noteHead: 'Zone', note: (x) => x['zoneName'] }, { head: 'First hour', text: (x) => rupees(x['firstHour']), num: true }, { head: 'Each next hour', text: (x) => rupees(x['nextHour']), num: true, from: 'md' }, { head: 'A day', text: (x) => rupees(x['day']), num: true, from: 'md' }, { head: 'A month', text: (x) => rupees(x['month']), num: true, from: 'lg' }],
    facts: (x) => [...fact('First hour', rupees(x['firstHour'])), ...fact('Each next hour', rupees(x['nextHour'])), ...fact('The most for a day', rupees(x['day'])), ...fact('Monthly pass', rupees(x['month'])), ...fact('Yearly pass', rupees(x['year'])), ...fact('Resident’s permit, a month', ifAny(x['residentMonth'])), ...fact('From', when(x['effectiveFrom'])), ...fact('Resolution', x['resolutionNo'])],
    actions: (x) => (can(o, 'parking.manage') ? [{ text: 'Set a new price', ask: () => parkRateAsk(o, x) }] : []), add: can(o, 'parking.manage') ? [{ text: 'Set a new price', ask: () => parkRateAsk(o) }] : [],
  }),

  bills: (o, _api, h) => ({
    path: '/bills', label: 'Bills', one: 'bill', many: 'bills', placeholder: 'Bill, name, account or property', icon: 'ri-file-text-line', emptyHeading: 'No bills here', emptyText: 'Raise the month’s bills to begin.',
    groups: [{ value: 'UNPAID', text: 'Not paid', count: count('UNPAID') }, { value: 'LATE', text: 'Late', count: count('LATE') }, { value: 'PAID', text: 'Paid', count: count('PAID') }, ALL], filters: [{ key: 'month', label: 'Month', options: monthOptions(0, -11) }, { key: 'category', label: 'Billed as', options: billedAs(o) }, wardFilter(o)],
    id: (x) => x['billNo'], title: (x) => x['name'], tag: (x) => (!x['isLatest'] ? { tone: 'neutral', text: 'On a later bill' } : Number(x['owedNow']) > 0 ? stateTag('DUE', `Owes ${rupees(x['owedNow'])}`, x['dueDate'] < dayFrom(0) || Number(x['owedNow']) > Number(x['current'])) : { tone: 'done', text: 'Paid' }),
    columns: [{ head: 'Who', text: (x) => x['name'], noteHead: 'Account', note: (x) => x['userNo'] }, { head: 'Billed as', text: (x) => x['categoryName'], from: 'md' }, { head: 'For', text: (x) => x['periodText'], noteHead: 'Bill', note: (x) => x['billNo'] }, { head: 'Pay by', text: (x) => when(x['dueDate']), from: 'lg' }, { head: 'Total', text: (x) => rupees(x['total']), num: true }],
    facts: (x) => [...fact('How it is worked out', x['working']), ...fact('This period', rupees(x['current'])), ...fact('Off, for days not collected', Number(x['rebate']) ? `${rupees(x['rebate'])} for ${x['missedDays']} days` : ''), ...fact('Off, concession', ifAny(x['concession'])), ...fact('Older dues', ifAny(x['arrears'])), ...fact('Late fee', ifAny(x['penalty'])), ...fact('Paid in advance', ifAny(x['advance'])), ...fact('Total', rupees(x['total'])), ...fact('Pay by', when(x['dueDate'])), ...fact('Address', x['address'])],
    actions: (x) => [{ text: 'See the bill', run: () => h.paper('bill', x['billNo']) }, ...(x['isLatest'] && Number(x['owedNow']) > 0 && can(o, 'payment.collect', 'payment.field') ? [{ text: 'Take the payment', run: () => h.pay('USER', x['userNo']) }] : []), { text: 'See the account', run: () => h.go(`accounts/${x['userNo']}`) }],
  }),

  activity: (_o, _api, h) => ({
    path: '/activity', label: 'Activity in User Charges', one: 'entry', many: 'entries', placeholder: 'Number, person or what was done', icon: 'ri-history-line', emptyHeading: 'Nothing done yet', emptyText: 'Every step taken in User Charges is written down here.', groupKey: 'area',
    groups: [ALL, ...([['MONEY', 'Money'], ['ACCOUNTS', 'Accounts and bills'], ['DUES', 'Dues and disputes'], ['STREET', 'On the street'], ['PLACES', 'Places and roads'], ['PARKING', 'Parking'], ['SETUP', 'Settings']] as const).map(([value, text]) => ({ value, text }))],
    filters: [{ key: 'since', label: 'From', kind: 'date', options: [] }, { key: 'until', label: 'Until', kind: 'date', options: [] }],
    id: (x) => x['id'], title: (x) => x['text'], tag: (x) => ({ tone: 'neutral', text: x['areaText'] }), stateHead: 'Part',
    columns: [{ head: 'What was done', text: (x) => x['text'] }, { head: 'By', text: (x) => x['actor'] }, { head: 'When', text: (x) => `${dateText(x['at'])}, ${timeText(x['at'])}`, from: 'md' }],
    facts: (x) => [...fact('By', x['actor']), ...fact('When', `${dateText(x['at'])}, ${timeText(x['at'])}`), ...fact('Number', x['no'], true), ...fact('From the computer at', x['address'])],
    actions: (x) => (x['no'] && x['page'] ? [{ text: 'Open the record', run: () => h.go(x['page'] === 'accounts' ? `accounts/${x['no']}` : `${x['page']}?search=${encodeURIComponent(x['no'])}`) }] : []),
  }),

  messages: (_o, _api, h) => ({
    path: '/messages', label: 'Messages sent', one: 'message', many: 'messages', placeholder: 'Mobile, words or number', icon: 'ri-message-2-line', emptyHeading: 'No messages yet', emptyText: 'Bills, receipts, reminders and decisions sent to people appear here.',
    groups: [ALL, { value: 'KEPT', text: 'To a mobile', count: count('KEPT') }, { value: 'NO_NUMBER', text: 'No mobile number', count: count('NO_NUMBER') }],
    filters: [{ key: 'since', label: 'From', kind: 'date', options: [] }, { key: 'until', label: 'Until', kind: 'date', options: [] }],
    id: (x) => x['id'], title: (x) => x['kindText'], tag: (x) => (x['state'] === 'NO_NUMBER' ? { tone: 'pending', text: 'No mobile number' } : { tone: 'neutral', text: 'Kept here' }),
    columns: [{ head: 'To', text: (x) => x['to'] || 'Nobody', note: (x) => x['kindText'], noteHead: 'About' }, { head: 'What it said', text: (x) => x['text'] }, { head: 'When', text: (x) => `${dateText(x['at'])}, ${timeText(x['at'])}`, from: 'md' }],
    facts: (x) => [...fact('To', x['to']), ...fact('About', x['no'], true), ...fact('When', `${dateText(x['at'])}, ${timeText(x['at'])}`), ...fact('In English', x['text']), ...fact('In Telugu', x['textTe'])],
    actions: (x) => (x['no'] && x['page'] ? [{ text: 'Open the record', run: () => h.go(x['page'] === 'accounts' ? `accounts/${x['no']}` : `${x['page']}?search=${encodeURIComponent(x['no'])}`) }] : []),
  }),
};

export const UCH_LISTS = new Set(Object.keys(LISTS));

/** Lists whose records do not bring their own history along; it is asked for when one is opened. */
export const UCH_STORIES = new Set<string>(['bulk', 'overdue', 'vending', 'receipts', 'notices', 'concessions', 'changes', 'differences', 'fines', 'pickups', 'orders', 'tickets', 'passes', 'parking-fines', 'leases', 'parking']);

export function uchSpec(kind: UchList, o: UchOptions, api: UchService, hooks: UchHooks): RegisterSpec<Row> {
  return { exports: true, ...LISTS[kind](o, api, hooks) };
}

// ---- longer forms ----------------------------------------------------------------------------------------------------------------

/** A fine on the spot: who (at least one way to know them again), the photo and the place. The amount goes up when it is not the first. */
export function fineAsk(o: UchOptions, api: UchService): Ask {
  return {
    heading: 'Give a fine', path: '/fines', saveText: 'Give the fine', intro: 'Give a mobile number, a vehicle or an account, so that a second time is known.',
    fields: [{ key: 'offenceCode', label: 'What for', kind: 'select', options: optionsOf(o.offences) }, { key: 'name', label: 'Name', kind: 'text', min: 2 }, { key: 'mobile', label: 'Mobile number', kind: 'mobile', optional: true }, { key: 'vehicleNo', label: 'Vehicle number', kind: 'text', optional: true, min: 4 }, { key: 'userNo', label: 'Account number', kind: 'text', optional: true, min: 3 }, { key: 'place', label: 'Where', kind: 'text', min: 3 }, { key: 'proof', label: 'Photo', kind: 'proof' }, { key: 'note', label: 'Note', kind: 'text', optional: true }],
    preview: {
      ready: (v) => !!v['offenceCode'],
      load: (b) => api.get('/fines/amount', { offence: b.offenceCode, mobile: /^[6-9]\d{9}$/.test(b.mobile || '') ? b.mobile : null, vehicle: b.vehicleNo, userNo: b.userNo }).pipe(mapPreview((p) => ({ rows: [{ label: p.times > 1 ? `Time ${p.times} in a year` : 'First time', value: rupees(p.amount), strong: true }] }))),
    },
    rules: (v) => [[!v['mobile'] && !v['vehicleNo'] && !v['userNo'], 'mobile', 'Give a mobile number, a vehicle or an account']],
    body: (v) => ({ ...v, vehicleNo: plate(v['vehicleNo']) }),
  };
}

const mapPreview = (f: (p: any) => AskPreview) => map(f);
const plate = (v: string | null | undefined) => (v ? v.replace(/[\s-]/g, '').toUpperCase() : null);

export function actionAsk(o: UchOptions, ticket?: Row): Ask {
  const kinds: [string, string][] = [['FINE', 'Fine it'], ['CLAMP', 'Clamp the wheel'], ['TOW', 'Tow it away']];
  return {
    heading: ticket ? `Fine or tow ${ticket['vehicleNo']}` : 'Fine, clamp or tow a vehicle', path: '/parking/actions', saveText: 'Save', intro: 'The owner is told by SMS when the city knows the mobile number.',
    fields: [{ key: 'kind', label: 'What is done', kind: 'choice', value: 'FINE', options: kinds.map(([value, text]) => ({ value, text })) }, { key: 'reasonCode', label: 'Why', kind: 'select', value: ticket ? 'OVERSTAY' : '', options: o.parkingFines.map((f) => ({ value: f.code, text: `${f.name}, ${rupees(f.amount)}` })) },
      { key: 'vehicleNo', label: 'Vehicle number', kind: 'text', min: 4, value: ticket?.['vehicleNo'] || '' }, { key: 'vehicleClass', label: 'Kind of vehicle', kind: 'select', value: ticket?.['vehicleClass'] || '', options: optionsOf(o.vehicles) }, { key: 'place', label: 'Where', kind: 'text', min: 3, value: ticket?.['placeName'] || '' }, { key: 'mobile', label: 'Mobile number', kind: 'mobile', optional: true, value: ticket?.['mobile'] || '' },
      { key: 'policeRef', label: 'Number given by the traffic police', kind: 'text', min: 3, when: (v) => v['kind'] === 'TOW' }, { key: 'keptAt', label: 'Where it is kept', kind: 'text', min: 3, when: (v) => v['kind'] === 'TOW' }, { key: 'proof', label: 'Photo', kind: 'proof' }],
    body: (v) => ({ ...v, vehicleNo: plate(v['vehicleNo']), ...(ticket ? { ticketNo: ticket['ticketNo'], placeCode: ticket['placeCode'] } : {}) }),
  };
}

export function returnAsk(api: UchService, place = ''): Ask {
  return {
    heading: 'Send a day’s return', path: '/parking/returns', saveText: 'Send it', intro: 'Sending a day again corrects it, until the month is closed.',
    fields: [{ key: 'placeCode', label: 'Place', kind: 'select', value: place, load: () => api.choices<any>('/parking/places', { runBy: 'CONTRACTOR' }, (p) => ({ value: p.code, text: p.name })) }, { key: 'returnDate', label: 'Day', kind: 'date', value: dayFrom(-1), max: dayFrom(0) }, { key: 'vehicles', label: 'Vehicles', kind: 'number', min: 0 }, { key: 'amount', label: 'Money collected (₹)', kind: 'money', min: 0 }],
  };
}

function parkRateAsk(o: UchOptions, x?: Row): Ask {
  return {
    heading: 'Set a new parking price', path: '/parking/rates', saveText: 'Save the price', intro: 'The price today stays until the new one starts.',
    fields: [{ key: 'zoneCode', label: 'Zone', kind: 'select', value: x?.['zoneCode'] || '', options: optionsOf(o.parkingZones) }, { key: 'vehicleClass', label: 'Kind of vehicle', kind: 'select', value: x?.['vehicleClass'] || '', options: optionsOf(o.vehicles) },
      ...([['firstHour', 'First hour (₹)'], ['nextHour', 'Each next hour (₹)'], ['day', 'The most for a day (₹)'], ['month', 'Monthly pass (₹)'], ['year', 'Yearly pass (₹)'], ['residentMonth', 'Resident’s permit, a month (₹)']] as [string, string][]).map(([key, label]) => ({ key, label, kind: 'money', min: 0, value: x ? Number(x[key] ?? 0) : '' } as AskField)),
      { key: 'effectiveFrom', label: 'Starts on', kind: 'date', value: dayFrom(1), min: dayFrom(0) }, { key: 'resolutionNo', label: 'Resolution number', kind: 'text', min: 3 }],
  };
}

function parkPlaceAsk(o: UchOptions, x?: Row): Ask {
  const byContractor = (v: any) => v['runBy'] === 'CONTRACTOR', bays = new Map<string, number>((x?.['bays'] || []).map((b: any) => [b.code, b.bays]));
  return {
    heading: x ? `Change ${x['name']}` : 'Add a parking place', path: (v) => `/parking/places/${encodeURIComponent(x?.['code'] || String(v['code']).trim().toUpperCase())}`, method: 'put', saveText: 'Save the place',
    fields: [
      ...(x ? [] : [{ key: 'code', label: 'Short code', kind: 'text', min: 2, hint: 'Capital letters, numbers and dashes, such as HMK-LOT-2' } as AskField]), { key: 'name', label: 'Name', kind: 'text', min: 3, value: x?.['name'] || '' }, { key: 'kind', label: 'Kind', kind: 'select', value: x?.['kind'] || '', options: optionsOf(o.parkingKinds) }, { key: 'zoneCode', label: 'Zone', kind: 'select', value: x?.['zoneCode'] || '', options: optionsOf(o.parkingZones) }, { key: 'wardId', label: 'Ward', kind: 'select', value: x?.['wardId'] || '', options: wardOptions(o) },
      { key: 'roadNo', label: 'Road', kind: 'text', value: x?.['roadNo'] || '', optional: true, when: (v) => v['kind'] === 'ROAD' }, { key: 'geometry', label: 'On the map', kind: 'shape', shape: (v) => (v['kind'] === 'ROAD' ? 'line' : 'area'), value: pointsOfShape(x?.['geometry']), hint: 'Bays along a road are drawn as a line; a lot is drawn round. Bays too near a junction are pointed out.', when: (v) => !!v['kind'] },
      ...o.vehicles.map((c) => ({ key: `bays_${c.code}`, label: `Bays: ${c.name.toLowerCase()}`, kind: 'number', min: 0, value: bays.get(c.code) ?? 0 } as AskField)), { key: 'opens', label: 'Opens', kind: 'time', value: x?.['opens'] || '08:00' }, { key: 'closes', label: 'Closes', kind: 'time', value: x?.['closes'] || '22:00' },
      { key: 'runBy', label: 'Run by', kind: 'choice', value: x?.['runBy'] || 'CITY', options: [{ value: 'CITY', text: 'The city' }, { value: 'CONTRACTOR', text: 'A contractor' }] }, { key: 'contractor', label: 'Contractor', kind: 'text', min: 3, value: x?.['contractor'] || '', when: byContractor }, { key: 'contractorMobile', label: 'Contractor’s mobile', kind: 'mobile', value: x?.['contractorMobile'] || '', when: byContractor, optional: true }, { key: 'contractorUsername', label: 'Contractor’s sign-in name', kind: 'text', optional: true, value: x?.['contractorUsername'] || '', when: byContractor },
      { key: 'leaseNo', label: 'Agreement number', kind: 'text', min: 2, value: x?.['leaseNo'] || '', when: byContractor }, { key: 'leaseTo', label: 'Agreement ends', kind: 'date', value: x?.['leaseTo'] || '', when: byContractor }, { key: 'leaseMonth', label: 'Rent a month (₹)', kind: 'money', min: 0, optional: true, value: x?.['leaseMonth'] ?? '', when: byContractor }, { key: 'sharePercent', label: 'City’s share of what is collected (%)', kind: 'number', min: 0, max: 100, optional: true, value: x?.['sharePercent'] ?? '', when: byContractor },
      { key: 'residents', label: 'Residents’ permits can be used here', kind: 'tick', optional: true, value: !!x?.['residents'] }, { key: 'clearOfFootpath', label: 'The bays keep clear of footpaths, hydrants and gates', kind: 'tick', value: !!x }, { key: 'isActive', label: 'In use', kind: 'tick', optional: true, value: x ? !!x['isActive'] : true },
    ],
    rules: (v) => [[byContractor(v) && !Number(v['leaseMonth']) && !Number(v['sharePercent']), 'leaseMonth', 'Give the rent or the city’s share'], [!o.vehicles.some((c) => Number(v[`bays_${c.code}`]) > 0), `bays_${o.vehicles[0]?.code}`, 'Give the bays for one kind of vehicle at least']],
    body: (v) => { const out: any = { code: x?.['code'] || String(v['code'] || '').toUpperCase(), bays: {} }; for (const [k, y] of Object.entries(v)) { if (k.startsWith('bays_')) { if (y) out.bays[k.slice(5)] = y; } else if (k !== 'code') out[k] = y; } return out; },
  };
}
