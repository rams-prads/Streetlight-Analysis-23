import { map } from 'rxjs/operators';
import { InvOffer, InvOptions, InvOrder, InvPage, InvPlan, InvPurchase, InvVendorRecord } from '../../core/models/inv.model';
import { dateText, plural } from '../../shared/format/pj-format';
import { Ask, AskField, AskValues, RegisterApi, RegisterSpec, fact } from '../../shared/register';
import { PjTone } from '../../shared/ui';
import type { InvHooks } from './inv-registers';
import { can, dayFrom, num, qty, rupees } from './inv-utils';

type Row = Record<string, any>;
const tally = (key: string) => (p: any) => p.counts?.[key];
const url = (...parts: string[]) => `/${parts.map(encodeURIComponent).join('/')}`;
const words = (v: unknown): string | null => String(v ?? '').trim() || null;

export type InvBuyList = 'purchases' | 'orders' | 'receipts' | 'contracts' | 'suppliers';

const PURCHASE_TONE: Record<string, PjTone> = { DRAFT: 'neutral', ASKED: 'pending', APPROVED: 'info', ORDERED: 'done', REFUSED: 'problem', CANCELLED: 'neutral' };
const ORDER_TONE: Record<string, PjTone> = { OPEN: 'info', PART: 'pending', DONE: 'done', CLOSED: 'neutral', CANCELLED: 'neutral' };

export const daysLate = (n: number): string => `${plural(n, 'day')} late`;
export const purchaseTag = (x: { state: string; stateText: string }): { tone: PjTone; text: string } => ({ tone: PURCHASE_TONE[x.state] || 'neutral', text: x.stateText });
export function orderTag(x: { state: string; stateText: string; lateDays: number; dueOn?: string | null }): { tone: PjTone; text: string } {
  const live = x.state === 'OPEN' || x.state === 'PART';
  if (live && x.lateDays > 0) return { tone: 'problem', text: daysLate(x.lateDays) };
  return { tone: live && x.dueOn === null ? 'pending' : ORDER_TONE[x.state] || 'neutral', text: x.stateText };  // all of it is here and waits to be inspected
}
export function receiptTag(x: Row): { tone: PjTone; text: string } {
  if (x['state'] === 'CANCELLED') return { tone: 'neutral', text: x['stateText'] };
  if (x['state'] === 'COUNTED') return { tone: x['late'] ? 'problem' : 'pending', text: x['late'] ? 'To be inspected, late' : x['stateText'] };
  if (x['toGoBack']) return { tone: 'pending', text: 'Some to send back' };
  return x['bill'] ? { tone: 'done', text: `Bill ${String(x['bill'].statusText).toLowerCase()}` } : x['toBill'] === false ? { tone: 'done', text: 'Accepted' } : { tone: 'info', text: 'Accepted, no bill yet' };
}

/** How a supplier did before, in a few words. */
export function recordText(r: InvVendorRecord | null | undefined): string {
  if (!r?.orders) return 'No orders before';
  return `${plural(r.orders, 'order')} before${r.deliveries ? `, ${r.late ? `${r.late} of ${plural(r.deliveries, 'delivery', 'deliveries')} late` : 'none late'}${r.refused ? `, ${r.refused} partly rejected` : ''}` : ''}`;
}

// ---- steps of a purchase ------------------------------------------------------------------------------------------------------------

/** The suppliers Finance pays, for a list to choose from. `ordering`: only those an order can go to. */
export const suppliersFrom = (api: RegisterApi, ordering = false) => () => api.get<InvPage<Row>>('/suppliers', { limit: 100 }).pipe(map((p) => p.items.filter((v) => !ordering || v['verified'])
  .map((v) => ({ value: String(v['id']), text: `${v['name']}${v['verified'] ? '' : ' (bank details not checked yet)'}` }))));

/** The route with everything said about it; `change` replaces a part. */
const routeBody = (x: InvPurchase, change: Row): Row => ({ route: x.route.code, reason: x.route.reason, reference: x.route.reference, splitReason: x.route.splitReason, fewQuotesReason: x.route.fewQuotesReason, ...change });

export const routeAsk = (x: InvPurchase): Ask => ({
  heading: 'How it is bought', intro: `The rules propose: ${x.route.proposedName}. ${x.route.proposedWhy}.`, path: url('purchases', x.purchaseNo, 'route'), method: 'put', saveText: 'Save it',
  fields: [
    { key: 'route', label: 'Route', kind: 'select', value: x.route.code, options: x.routes.map((r) => ({ value: r.value, text: r.value === x.route.proposed ? `${r.text} (as the rules propose)` : r.text })) },
    { key: 'reason', label: 'Why this route and not the one the rules propose', kind: 'long', min: 10, value: x.route.reason || '', when: (v) => v['route'] !== x.route.proposed },
    { key: 'reference', label: 'Tender or bid number', kind: 'text', optional: !x.route.tender, value: x.route.reference || '', hint: 'For a bid on GeM or a tender' },
  ],
  body: (v) => routeBody(x, { route: v['route'], reason: v['route'] === x.route.proposed ? null : words(v['reason']), reference: words(v['reference']) }),
});
export const splitAsk = (x: InvPurchase): Ask => ({
  heading: 'Why it is bought separately', intro: `Taken together with what was bought in the last ${x.split!.days} days, this comes to ${rupees(x.split!.total)}, and the rules would ask for: ${x.split!.route}. Whoever approves will see your answer.`,
  path: url('purchases', x.purchaseNo, 'route'), method: 'put', saveText: 'Save it', fields: [{ key: 'splitReason', label: 'Why', kind: 'long', min: 10, value: x.route.splitReason || '' }], body: (v) => routeBody(x, { splitReason: words(v['splitReason']) }),
});
export const fewAsk = (x: InvPurchase): Ask => ({
  heading: 'Why there are fewer offers', intro: `This route compares at least ${x.route.quotes}. Whoever approves will see your answer.`, path: url('purchases', x.purchaseNo, 'route'), method: 'put', saveText: 'Save it',
  fields: [{ key: 'fewQuotesReason', label: 'Why', kind: 'long', min: 10, value: x.route.fewQuotesReason || '' }], body: (v) => routeBody(x, { fewQuotesReason: words(v['fewQuotesReason']) }),
});
export const chooseAsk = (x: InvPurchase, q: InvOffer): Ask => ({
  heading: `Choose ${q.vendorName}`, intro: `It is ${rupees(q.over)} more than the lowest offer. Say why it is still the better one.`, path: url('purchases', x.purchaseNo, 'choose'), saveText: 'Choose it',
  fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 10 }], body: (v) => ({ quoteId: q.id, reason: words(v['reason']) }),
});
export const minutesAsk = (x: InvPurchase): Ask => ({
  heading: 'What the committee decided', intro: `At least ${plural(x.committeeMembers, 'member')} take part.`, path: url('purchases', x.purchaseNo, 'minutes'), saveText: 'Keep the minutes',
  fields: [
    { key: 'metOn', label: 'It met on', kind: 'date', value: x.minutes?.metOn || dayFrom(0), max: dayFrom(0) },
    { key: 'members', label: 'Who took part', kind: 'rows', one: 'member', value: x.minutes?.members || Array.from({ length: x.committeeMembers }, () => ({ name: '', post: '' })), cells: [{ key: 'name', label: 'Name', kind: 'text' }, { key: 'post', label: 'Post', kind: 'text' }] },
    { key: 'text', label: 'What it compared and what it recommends', kind: 'long', min: 20, value: x.minutes?.text || '' }, { key: 'papers', label: 'The signed minutes', kind: 'files', optional: true },
  ],
  rules: (v) => [[(v['members'] || []).length < x.committeeMembers, 'members', `Add at least ${plural(x.committeeMembers, 'member')}`]],
});

export function orderAsk(x: InvPurchase, api: RegisterApi): Ask {
  const q = x.quotes.find((o) => o.chosen)!, one = x.lines.length === 1, inParts = (v: AskValues) => v['when'] === 'parts';
  return {
    heading: `Order from ${q.vendorName}`, intro: `${rupees(q.total)} with tax${x.budget ? ', set aside in the budget as soon as it is ordered' : ''}.`, path: url('purchases', x.purchaseNo, 'order'), saveText: 'Place the order',
    fields: [
      ...(q.vendorId ? [] : [{ key: 'vendorId', label: `${q.vendorName}, as Finance knows it`, kind: 'select', load: suppliersFrom(api, true), hint: 'If it is not in the list, ask the accountant to add it first' } as AskField]),
      ...(x.route.makers ? [{ key: 'gemNo', label: 'Order number on GeM', kind: 'text', min: 5, hint: 'Place the order on GeM first, then enter its number' } as AskField] : []),
      { key: 'when', label: 'When it comes', kind: 'choice', value: 'once', options: [{ value: 'once', text: `All of it by ${dateText(dayFrom(q.deliveryDays))}`, help: `The supplier offered ${plural(q.deliveryDays, 'day')}` }, { value: 'parts', text: 'In parts, on different days' }] },
      { key: 'due', label: 'Deliveries', kind: 'rows', one: 'delivery', when: inParts, value: x.lines.map((l) => ({ lineNo: String(l.lineNo), days: q.deliveryDays, quantity: l.quantity })), hint: 'They have to add up to what is bought',
        cells: [...(one ? [] : [{ key: 'lineNo', label: 'Item', kind: 'select' as const, options: x.lines.map((l) => ({ value: String(l.lineNo), text: l.name })) }]), { key: 'days', label: 'Days from today', kind: 'number', min: 0 }, { key: 'quantity', label: one ? `Quantity (${x.lines[0].unit})` : 'Quantity', kind: 'number', min: 0.001 }] },
      { key: 'percentAWeek', label: 'Penalty for each week late (%)', kind: 'number', min: 0, max: 100, value: x.terms.percentAWeek }, { key: 'mostPercent', label: 'Penalty at the most (%)', kind: 'number', min: 0, max: 100, value: x.terms.mostPercent },
      { key: 'terms', label: 'Other terms', kind: 'long', optional: true, hint: 'Printed on the order' },
    ],
    rules: (v) => {
      const wrong = inParts(v) ? x.lines.find((l) => Math.abs((v['due'] as Row[]).filter((d) => one || String(d['lineNo']) === String(l.lineNo)).reduce((s, d) => s + Number(d['quantity'] || 0), 0) - l.quantity) > 0.0005) : undefined;
      return [[!!wrong, 'due', wrong ? `The deliveries of ${wrong.name} have to add up to ${qty(wrong.quantity, wrong.unit)}` : '']];
    },
    body: (v) => ({
      vendorId: v['vendorId'] || null, gemNo: words(v['gemNo']), terms: words(v['terms']), percentAWeek: Number(v['percentAWeek']), mostPercent: Number(v['mostPercent']),
      due: inParts(v) ? (v['due'] as Row[]).map((d) => ({ lineNo: one ? x.lines[0].lineNo : Number(d['lineNo']), dueOn: dayFrom(Number(d['days'])), quantity: Number(d['quantity']) })) : [],
    }),
  };
}

export const extendAsk = (x: InvOrder): Ask => ({
  heading: 'Give more time', intro: `For what has not come yet. The supplier is told. No penalty is taken for the days you give.`, path: url('orders', x.orderNo, 'extend'), saveText: 'Give the time',
  fields: [{ key: 'dueOn', label: 'New last day', kind: 'date', min: dayFrom(0) }, { key: 'reason', label: 'Why', kind: 'long', min: 5 }],
});
export const sentBackAsk = (no: string): Ask => ({ heading: 'Sent back to the supplier', path: url('receipts', no, 'sent-back'), saveText: 'Record it', fields: [{ key: 'on', label: 'On', kind: 'date', value: dayFrom(0), max: dayFrom(0) }, { key: 'note', label: 'Note', kind: 'text', optional: true, hint: 'Who took it, in which vehicle' }] });

// ---- contracts and the plan -----------------------------------------------------------------------------------------------------------

export const contractAsk = (api: RegisterApi): Ask => ({
  heading: 'Add a rate contract', intro: 'Prices agreed for a period. While it runs, its items are ordered at once, with no offers to compare.', path: '/contracts', saveText: 'Add it',
  fields: [
    { key: 'contractNo', label: 'Number of the contract', kind: 'text', min: 2 }, { key: 'vendorId', label: 'Supplier', kind: 'select', load: suppliersFrom(api, true) }, { key: 'validFrom', label: 'From', kind: 'date', value: dayFrom(0) }, { key: 'validTo', label: 'Until', kind: 'date', min: dayFrom(1), value: dayFrom(365) },
    { key: 'deliveryDays', label: 'Delivers in (days)', kind: 'number', min: 1, max: 365, value: 15 },
    { key: 'lines', label: 'Items and prices', kind: 'rows', one: 'item', value: [{ item: '', rate: '', gstPercent: 18 }], cells: [{ key: 'item', label: 'Item code', kind: 'text' }, { key: 'rate', label: 'Price for one, before tax (₹)', kind: 'number', min: 0.01 }, { key: 'gstPercent', label: 'GST (%)', kind: 'number', min: 0, value: 18 }] },
  ],
  rules: (v) => [[!!v['validFrom'] && !!v['validTo'] && v['validTo'] <= v['validFrom'], 'validTo', 'The last day comes after the first']],
  body: (v) => ({ ...v, deliveryDays: Number(v['deliveryDays']), lines: (v['lines'] as Row[]).map((l) => ({ item: String(l['item']).trim().toUpperCase(), rate: Number(l['rate']), gstPercent: Number(l['gstPercent']) })) }),
});

export const planAsk = (years: string[]): Ask => ({
  heading: 'Work out the year’s plan', intro: 'From what each department used so far. You can change any quantity before it goes for approval.', path: '/plans', saveText: 'Work it out',
  fields: [{ key: 'year', label: 'Year', kind: 'select', value: years.length === 1 ? years[0] : '', options: years.map((y) => ({ value: y, text: y })) }, { key: 'growthPercent', label: 'More or less than last year (%)', kind: 'number', min: -50, max: 200, value: 0, hint: 'Such as 5 for five in a hundred more' }],
});
export const planLineAsk = (o: InvOptions, plan: InvPlan, x?: Row): Ask => ({
  heading: x ? `Change ${x['name']}` : 'Add an item to the plan', intro: x ? `For ${x['departmentName']}. ${qty(x['used'], x['unit'])} was used in a year. Enter 0 to take it out.` : undefined, path: url('plans', plan.year, 'lines'), method: 'put', saveText: 'Save it',
  fields: [
    ...(x ? [] : [{ key: 'department', label: 'Department', kind: 'select', options: o.departments.map((d) => ({ value: d.code, text: d.name })) } as AskField, { key: 'item', label: 'Item code', kind: 'text', min: 2 } as AskField]),
    { key: 'quantity', label: x ? `Quantity for the year (${x['unit']})` : 'Quantity for the year', kind: 'number', min: 0, value: x?.['quantity'] ?? '' }, { key: 'note', label: 'Note', kind: 'text', optional: true, value: x?.['note'] },
  ],
  body: (v) => ({ department: x?.['department'] || v['department'], item: x?.['code'] || String(v['item']).trim().toUpperCase(), quantity: Number(v['quantity']), note: words(v['note']) }),
});

// ---- lists -----------------------------------------------------------------------------------------------------------------------------

export const BUY_LISTS: Record<InvBuyList, (o: InvOptions, h: InvHooks) => RegisterSpec<any>> = {
  purchases: (o, h) => ({
    path: '/purchases', label: 'Purchases', one: 'purchase', many: 'purchases', placeholder: 'Number, title, item or supplier', icon: 'ri-shopping-cart-2-line', emptyHeading: 'No purchases here', emptyText: 'A purchase starts from what is to be bought, or from a list you make.',
    groupKey: 'view', groups: [{ value: 'open', text: 'All open', count: tally('open') }, { value: 'decide', text: 'For you to decide', count: tally('decide') }, { value: 'order', text: 'To be ordered', count: tally('order') }, { value: 'ordered', text: 'Ordered', count: tally('ordered') }, { value: 'all', text: 'All', count: tally('all') }],
    id: (x) => x['purchaseNo'], title: (x) => x['title'], tag: purchaseTag,
    columns: [
      { head: 'What for', text: (x) => x['title'], noteHead: 'Number', note: (x) => x['purchaseNo'] }, { head: 'How it is bought', text: (x) => x['route'], noteHead: 'Look at', note: (x) => (x['split'] ? 'Bought before, a short time ago' : ''), from: 'md' },
      { head: 'Supplier', text: (x) => x['vendorName'] || '', from: 'lg' }, { head: 'Worth', text: (x) => `${x['estimated'] ? 'About ' : ''}${rupees(x['value'])}`, num: true }, { head: 'Needed by', text: (x) => dateText(x['neededBy']), noteHead: 'Late', note: (x) => (x['late'] ? 'Late' : ''), from: 'lg' },
    ],
    facts: () => [], opens: (x) => h.go(`purchases/${x['purchaseNo']}`), add: can(o, 'buy.manage') ? [{ text: 'Start a purchase', run: () => h.go('buy') }, { text: 'What is to be bought', run: () => h.go('plan') }] : [],
  }),

  orders: (o, h) => ({
    path: '/orders', label: 'Orders', one: 'order', many: 'orders', placeholder: 'Number, supplier or item', icon: 'ri-file-paper-2-line', emptyHeading: 'No orders here', emptyText: 'An order is placed once its purchase is approved.',
    groupKey: 'view', groups: [{ value: 'open', text: 'Not all received', count: tally('open') }, { value: 'late', text: 'Late', count: tally('late') }, { value: 'done', text: 'Finished', count: tally('done') }, { value: 'all', text: 'All', count: tally('all') }],
    id: (x) => x['orderNo'], title: (x) => x['vendorName'], tag: orderTag as (x: Row) => { tone: PjTone; text: string },
    columns: [
      { head: 'Supplier', text: (x) => x['vendorName'], noteHead: 'Number', note: (x) => x['orderNo'] }, { head: 'What', text: (x) => (x['items'] > 1 ? `${x['first']} and ${x['items'] - 1} more` : x['first']), from: 'md' },
      { head: 'Received', text: (x) => `${Math.round(100 * x['share'])}%`, num: true, progress: true, meter: (x) => 100 * x['share'] }, { head: 'Next due', text: (x) => (x['dueOn'] ? dateText(x['dueOn']) : ''), from: 'lg' },
      ...(can(o, 'value.view') ? [{ head: 'Worth', text: (x: Row) => rupees(x['amount']), num: true, from: 'lg' as const }] : [{ head: 'To', text: (x: Row) => x['store'], from: 'lg' as const }]),
    ],
    facts: () => [], opens: (x) => h.go(`orders/${x['orderNo']}`),
  }),

  receipts: (o, h) => ({
    path: '/receipts', label: 'Goods received', one: 'delivery', many: 'deliveries', placeholder: 'Number, order, challan or supplier', icon: 'ri-inbox-archive-line', emptyHeading: 'Nothing here', emptyText: 'When goods come, open their order and count them in.',
    groupKey: 'view', groups: [{ value: 'all', text: 'All', count: tally('all') }, { value: 'inspect', text: 'To be inspected', count: tally('inspect') }, { value: 'back', text: 'To send back', count: tally('back') }, ...(can(o, 'value.view') ? [{ value: 'bill', text: 'No bill yet', count: tally('bill') }] : [])],
    id: (x) => x['receiptNo'], title: (x) => x['vendorName'], tag: receiptTag,
    columns: [
      { head: 'Supplier', text: (x) => x['vendorName'], noteHead: 'Number', note: (x) => x['receiptNo'] }, { head: 'Came on', text: (x) => dateText(x['cameOn']), noteHead: 'Challan', note: (x) => x['challanNo'] }, { head: 'Order', text: (x) => x['orderNo'], from: 'lg' },
      { head: 'Items', text: (x) => String(x['items']), num: true, from: 'md' }, ...(can(o, 'value.view') ? [{ head: 'Accepted', text: (x: Row) => (num(x['value']) ? rupees(x['value']) : ''), num: true, from: 'md' as const }] : [{ head: 'Store', text: (x: Row) => x['store'], from: 'lg' as const }]),
    ],
    facts: () => [], opens: (x) => h.go(`receipts/${x['receiptNo']}`), add: can(o, 'goods.receive') ? [{ text: 'Count goods in', run: () => h.go('orders') }] : [],
  }),

  contracts: (o, h) => ({
    path: '/contracts', label: 'Rate contracts', one: 'price', many: 'prices', placeholder: 'Item, supplier or number', icon: 'ri-price-tag-2-line', emptyHeading: 'No rate contracts', emptyText: 'Add the prices the city has agreed with its suppliers.',
    groupKey: 'view', groups: [{ value: 'now', text: 'Running' }, { value: 'ended', text: 'Ended' }],
    id: (x) => x['id'], title: (x) => `${x['itemName']}, ${x['vendorName']}`, tag: (x) => ({ ON: { tone: 'done' as PjTone, text: 'Running' }, COMING: { tone: 'info' as PjTone, text: 'Not started' }, ENDING: { tone: 'pending' as PjTone, text: `Ends in ${plural(x['daysLeft'], 'day')}` } } as Record<string, { tone: PjTone; text: string }>)[x['state']] || { tone: 'neutral', text: 'Ended' },
    columns: [
      { head: 'Item', text: (x) => x['itemName'], noteHead: 'Code', note: (x) => x['itemCode'] }, { head: 'Supplier', text: (x) => x['vendorName'], noteHead: 'Contract', note: (x) => x['contractNo'] }, { head: 'Price with tax', text: (x) => `${rupees(x['withTax'])} for one ${x['unit']}`, num: true },
      { head: 'Delivers in', text: (x) => plural(x['deliveryDays'], 'day'), from: 'lg' }, { head: 'Until', text: (x) => dateText(x['validTo']), from: 'md' },
    ],
    facts: (x) => [...fact('Contract', x['contractNo'], true), ...fact('Supplier', x['vendorName']), ...fact('Price before tax', rupees(x['rate'])), ...fact('GST', `${x['gstPercent']}%`), ...fact('Price with tax', rupees(x['withTax'])), ...fact('Runs', `${dateText(x['validFrom'])} to ${dateText(x['validTo'])}`), ...fact('Delivers in', plural(x['deliveryDays'], 'day')), ...fact('Ended', x['endedOn'] && dateText(x['endedOn'])), ...fact('Why it ended', x['endReason'])],
    actions: (x) => [
      ...(can(o, 'buy.manage') && !x['endedOn'] && x['daysLeft'] >= 0 ? [{ text: 'End it now', danger: true, ask: (): Ask => ({ heading: 'End this price', intro: 'Later orders for this item will need offers again.', path: url('contracts', x['id'], 'end'), saveText: 'End it', danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] }) }] : []),
      { text: 'Open the item', run: () => h.go(`items/${x['itemCode']}`) },
    ],
    add: can(o, 'buy.manage') ? [{ text: 'Add a contract', ask: () => contractAsk(h.api) }] : [],
  }),

  suppliers: (_o, h) => ({
    path: '/suppliers', label: 'Suppliers', one: 'supplier', many: 'suppliers', placeholder: 'Name, number or GST number', icon: 'ri-truck-line', emptyHeading: 'No suppliers yet', emptyText: 'The accountant adds suppliers in Finance, where their bank details are checked.',
    id: (x) => x['id'], title: (x) => x['name'], stateHead: 'For orders', tag: (x) => (x['verified'] ? { tone: 'done', text: 'Can be ordered from' } : { tone: 'pending', text: 'Being checked in Finance' }),
    columns: [
      { head: 'Supplier', text: (x) => x['name'], noteHead: 'Number', note: (x) => x['number'] }, { head: 'Orders', text: (x) => String(x['record'].orders), num: true }, { head: 'Deliveries', text: (x) => String(x['record'].deliveries), num: true, from: 'md' },
      { head: 'Late', text: (x) => String(x['record'].late), num: true, from: 'md' }, { head: 'Partly rejected', text: (x) => String(x['record'].refused), num: true, from: 'lg' },
    ],
    facts: (x) => [...fact('Number', x['number'], true), ...fact('GST number', x['gstin'], true), ...fact('Mobile', x['mobile'], true), ...fact('So far', recordText(x['record']))],
    actions: (x) => [{ text: 'See its orders', run: () => h.go(`orders?view=all&search=${encodeURIComponent(x['name'])}`) }],
  }),
};
