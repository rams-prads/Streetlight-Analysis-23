import { TestBed } from '@angular/core/testing';
import { UrlSegment } from '@angular/router';
import { of, throwError } from 'rxjs';
import { invLabel, invPage } from '../../app.routes';
import { InvCountLine, InvDisposal, InvItem, InvOptions, InvOrder, InvOrderLine, InvPurchase, InvReceipt, InvReceiptLine, InvRequestLine, InvVehicle, InvWorker, InvReport, InvTool } from '../../core/models/inv.model';
import { InvService } from '../../core/services/inv.service';
import { Ask } from '../../shared/register';
import { tableOf } from '../../shared/register/register-export';
import { labelPage, rememberLabel, takeLabel } from './inv-link';
import { INV_NAV } from './inv-nav';
import { percentText, reportRows } from './inv-report';
import { INV_LISTS, InvList, arrivedAsk, invSpec, itemAsk, linkOf, lostAsk, returnAsk, sendAsk, storeAsk, usedAsk, writeOffAsk } from './inv-registers';
import { can, count, expiryText, lastsText, qty, requestTag, sum } from './inv-utils';
import { InvJobMaterialComponent } from './parts/inv-job-material.component';
import { InvLevelComponent } from './parts/inv-level.component';
import { boardAsk, countAsk, fillAsk, gearAsk, offText, rateText, recoverAsk, soldAsk, toolTag, vehicleTag, waysFor } from './inv-care';
import { shelvesOf } from './sections/inv-count.component';
import { bookOf } from './sections/inv-dispose.component';
import { scanLink } from './parts/inv-scan.component';
import { paperOf } from './parts/inv-sheets.component';
import { InvCountInComponent, countSays } from './dialogs/inv-count-in.component';
import { orderTag, purchaseTag, receiptTag } from './inv-buying';
import { linesOf, titleFor } from './sections/inv-buy.component';
import { queueLink } from './sections/inv-home.component';
import { orderSteps } from './sections/inv-order.component';
import { purchaseSteps, InvPurchaseComponent } from './sections/inv-purchase.component';
import { InvReceiptComponent, inspectProblem } from './sections/inv-receipt.component';
import { keptAt } from './sections/inv-request.component';

const O = {
  can: ['items.view', 'items.manage', 'stock.give', 'value.view'], username: 'keeper', wards: [{ id: 'w1', number: 1, name: 'One' }], units: ['m', 'no.'], jobTypes: [], storeKinds: [{ value: 'SITE', text: 'At a work' }],
  stores: [{ code: 'CEN', name: 'Central store', kind: 'CENTRAL', mine: true, latitude: null, longitude: null }, { code: 'WGL', name: 'Zone store', kind: 'ZONAL', mine: false, latitude: null, longitude: null }],
  categories: [{ code: 'PIPE', name: 'Pipes' }], departments: [{ code: 'WATER', name: 'Water', mine: true }], keepers: [{ value: 'keeper', text: 'B. Ramesh' }],
} as unknown as InvOptions;
const HOOKS = { go: () => {}, labels: () => {}, paper: () => {}, api: { get: () => of(null), post: () => of(null) } } as any;
const url = (path: string) => path.split('/').map((p) => new UrlSegment(p, {}));
const PIPE = { code: 'PIPE110', name: 'PVC pipe', nameTe: null, unit: 'm', free: 60, held: 100, kept: 40, minQty: 50, reorderQty: 80, maxQty: 200, standing: 'REORDER' } as InvItem;

describe('Stores: pages', () => {
  it('knows its own addresses and nobody else’s', () => {
    expect(invPage(url('modules/inv/requests/REQ-1'))?.posParams?.['view'].path).toBe('REQ-1');
    expect(invPage(url('modules/tpl/requests'))).toBeNull();
    expect(invPage(url('modules/inv/a/b/c'))).toBeNull();
    expect(invLabel(url('s/i/PIPE110'))).not.toBeNull();
    expect(invLabel(url('s/i'))).toBeNull();
  });

  it('gives every page one place in the menu, and a permission', () => {
    const pages = INV_NAV.flatMap((g) => g.items);
    expect(new Set(pages.map((p) => p.section)).size).toBe(pages.length);
    expect(pages.every((p) => p.en && p.te && p.hint && p.permission.length)).toBe(true);
    expect(can(O, 'stock.give')).toBe(true);
    expect(can(O, 'settings.manage')).toBe(false);
    expect(can(null, 'items.view')).toBe(false);
  });

  it('describes each list fully, with as many cells as headings', () => {
    expect(INV_LISTS.size).toBe(25);
    for (const kind of INV_LISTS) {
      const spec = invSpec(kind as InvList, O, HOOKS);
      expect(spec.path.startsWith('/')).toBe(true);
      expect(spec.one && spec.many && spec.emptyHeading).toBeTruthy();
      expect(tableOf(spec, []).heads.length).toBeGreaterThan(1);
    }
  });

  it('opens the record itself, or its list searched for it', () => {
    expect(linkOf('request', 'REQ-1')).toBe('requests/REQ-1');
    expect(linkOf('slip', 'SLP-1')).toBe('slips?view=all&search=SLP-1');
    expect(linkOf('messages', 'A&B')).toBe('messages?search=A%26B');
    expect(queueLink({ page: 'transfers', view: 'open' })).toBe('moves?view=open');
    expect(queueLink({ page: 'items', view: null })).toBe('items');
    expect(queueLink({ page: 'plan', view: 'year' })).toBe('plan/year');
    expect(queueLink({ page: 'orders', view: 'late' })).toBe('orders?view=late');
    expect(linkOf('order', 'PO-1')).toBe('orders/PO-1');
    expect(linkOf('plan', '2027-28')).toBe('plan/year');
  });
});

describe('Stores: labels', () => {
  beforeEach(() => sessionStorage.clear());

  it('leads to an item, a shelf or a tool, and nowhere else', () => {
    expect(labelPage(['i', 'pipe110'])).toBe('items/PIPE110');
    expect(labelPage(['b', 'CEN', 'A1'])).toBe('stock?store=CEN&bin=A1');
    expect(labelPage(['t', 'tl-2612-00004'])).toBe('tools/TL-2612-00004');
    expect(labelPage(['b', 'CEN'])).toBe('');
    expect(labelPage(['i', '../settings'])).toBe('');
    expect(labelPage(['x', 'PIPE110'])).toBe('');
  });

  it('is opened once after signing in, and forgotten after half an hour', () => {
    rememberLabel('items/PIPE110', 1000);
    expect(takeLabel(2000)).toBe('items/PIPE110');
    expect(takeLabel(2000)).toBe('');
    rememberLabel('items/PIPE110', 1000);
    expect(takeLabel(1000 + 31 * 60 * 1000)).toBe('');
  });

  it('opens what was scanned', () => {
    expect(scanLink({ kind: 'SHELF', code: 'A1', name: '', store: 'CEN' })).toBe('stock?store=CEN&bin=A1');
    expect(scanLink({ kind: 'TRANSFER', code: 'TRF-1', name: '' })).toBe('moves?view=all&search=TRF-1');
    expect(scanLink({ kind: 'TOOL', code: 'TL-1', name: '' })).toBe('tools/TL-1');
  });
});

describe('Stores: quantities', () => {
  it('writes and adds them without dust', () => {
    expect(count('12.500')).toBe('12.5');
    expect(qty(150000, 'kg')).toBe('1,50,000\u00a0kg');
    expect(sum(0.1, 0.2)).toBe(0.3);
    const line = { held: [{ store: 'CEN', name: '', quantity: 2.1 }, { store: 'WGL', name: '', quantity: 1 }, { store: 'CEN', name: '', quantity: 0.2 }] } as InvRequestLine;
    expect(keptAt(line, 'CEN')).toBe(2.3);
  });

  it('says how long an item lasts and how near its last day is', () => {
    expect(lastsText({ free: 10, lastsDays: 1 })).toBe('Lasts about 1 day');
    expect(lastsText({ free: 10, lastsDays: 180 })).toBe('Lasts about 6 months');
    expect(lastsText({ free: 10, lastsDays: null })).toBe('Not used lately');
    expect(lastsText({ free: 0, lastsDays: 0 })).toBe('');
    expect(expiryText(null)).toBeNull();
    expect(expiryText(-1)?.tone).toBe('problem');
    expect(expiryText(1)?.text).toBe('1 day left');
    expect(expiryText(61)?.tone).toBe('neutral');
    expect(requestTag({ state: 'READY', stateText: 'Ready', late: true }).tone).toBe('problem');
  });

  it('draws the level against the most, and stays inside the bar', () => {
    const f = TestBed.createComponent(InvLevelComponent);
    f.componentRef.setInput('x', PIPE);
    f.detectChanges();
    expect(f.componentInstance.at(60)).toBe(30);
    expect(f.componentInstance.at(900)).toBe(100);
    expect(f.nativeElement.querySelector('.il-free').className).toContain('pending');
    expect(f.componentInstance.says()).toContain('60\u00a0m free to give');
  });
});

describe('Stores: forms', () => {
  const broken = (a: any, v: any) => a.rules(v).filter((r: any) => r[0]).map((r: any) => r[1]);

  it('keeps the levels of an item in order and asks how to handle a dangerous one', () => {
    const a = itemAsk(O);
    expect(broken(a, { minQty: 5, reorderQty: 10, maxQty: 50 })).toEqual([]);
    expect(broken(a, { minQty: 20, reorderQty: 10, maxQty: 5 })).toEqual(['reorderQty', 'maxQty']);
    expect(broken(a, { minQty: 0, reorderQty: 0, maxQty: 0, hazardous: true })).toEqual(['careNote']);
    expect((a.body!({ code: 'pipe9' }) as any).code).toBe('PIPE9');
    expect(itemAsk(O, PIPE).fields.some((f) => f.key === 'code')).toBe(false);
  });

  it('puts a store on the map and offers who can keep it', () => {
    const a = storeAsk(O);
    expect(a.body!({ code: 'cen', place: { coordinates: [79.5, 18] } })).toMatchObject({ code: 'CEN', longitude: 79.5, latitude: 18 });
    expect(a.body!({ code: 'cen', place: null })).toMatchObject({ longitude: null, latitude: null });
    expect(a.fields.find((f) => f.key === 'keepers')?.options).toEqual(O.keepers);
  });

  it('sends only from a store of one’s own, to a different one', () => {
    const a = sendAsk(O, HOOKS.api);
    expect(a.fields[0].value).toBe('CEN');
    expect((a.fields[0].options as any[]).length).toBe(1);
    expect(broken(a, { fromStore: 'CEN', toStore: 'CEN' })).toEqual(['toStore']);
    expect((a.body!({ lines: [{ item: 'pipe110', quantity: 3 }] }) as any).lines[0].item).toBe('PIPE110');
  });

  it('accounts for each line of a slip that is still out', () => {
    const slip = { slipNo: 'SLP-1', givenTo: 'M. Suresh', lines: [{ id: 'a', name: 'Pipe', unit: 'm', out: 4 }, { id: 'b', name: 'Tape', unit: 'roll', out: 0 }] };
    const back = returnAsk(slip);
    expect(back.fields.filter((f) => f.key.startsWith('n') && f.kind === 'number').map((f) => f.key)).toEqual(['na']);
    expect(broken(back, { na: 0 })).toEqual(['na']);
    expect((back.body!({ na: 2, damaged: 'yes' }) as any).lines).toEqual([{ lineId: 'a', quantity: 2, damaged: true }]);
    expect((usedAsk(slip).body!({ na: 0 }) as any).lines).toEqual([]);
  });

  it('counts in a transfer, a line with nothing too, and explains only what is missing', () => {
    const t = { transferNo: 'TRF-1', fromName: 'Central', lines: [{ id: 'a', name: 'Pipe', unit: 'm', missing: 3, askedLost: 0 }, { id: 'b', name: 'Tape', unit: 'roll', missing: 2, askedLost: 2 }] };
    expect((arrivedAsk(t).body!({ na: 0, nb: 2 }) as any).lines.map((l: any) => l.quantity)).toEqual([0, 2]);
    expect(lostAsk(t).fields[0].options).toHaveLength(1);
    expect(lostAsk(t).fields[1].value).toBe(3);
  });

  it('offers "past its last day" only for stock that is', () => {
    const lot = { id: 'x', name: 'Bleach', unit: 'kg', quantity: 5, bin: null, lotNo: null, store: 'CEN', storeName: 'Central', daysLeft: 3 };
    expect((writeOffAsk(lot).fields[0].options as any[]).map((x) => x.value)).toEqual(['DAMAGED', 'LOST']);
    expect(writeOffAsk({ ...lot, daysLeft: -1 }).fields[0].value).toBe('EXPIRED');
  });

  it('prints a slip in both languages, with who gave and who took', () => {
    const p = paperOf('slip', { slipNo: 'SLP-1', givenAt: '2026-12-01T10:00:00', storeName: 'Central', givenTo: 'M. Suresh', givenBy: 'B. Ramesh', lines: [{ name: 'Pipe', nameTe: 'పైపు', unit: 'm', quantity: 4, bin: 'A1', lotNo: null }] });
    expect(p.rows).toEqual([['పైపు / Pipe', 'A1', '4\u00a0m']]);
    expect(p.signs!.map((s) => s[1])).toEqual(['B. Ramesh', 'M. Suresh']);
  });
});

describe('Stores: on another module’s job', () => {
  const show = (api: any) => {
    TestBed.configureTestingModule({ providers: [{ provide: InvService, useValue: api }] });
    const f = TestBed.createComponent(InvJobMaterialComponent);
    f.componentRef.setInput('jobType', 'WATER_COMPLAINT');
    f.componentRef.setInput('jobRef', 'WC-1');
    f.detectChanges();
    return f;
  };

  it('shows nothing when the stores are not in use or not this person’s to see', () => {
    expect(show({ get: () => of({ on: false, requests: [] }) }).nativeElement.querySelector('section')).toBeNull();
    TestBed.resetTestingModule();
    expect(show({ get: () => throwError(() => ({ status: 403 })) }).nativeElement.querySelector('section')).toBeNull();
  });

  it('asks for material for the job, once each item has a quantity', () => {
    const sent: any[] = [];
    const f = show({ get: () => of({ on: true, department: 'WATER', canAsk: true, requests: [] }), post: (p: string, body: any) => { sent.push([p, body]); return of({ requestNo: 'REQ-9' }); } });
    const c = f.componentInstance;
    c.start();
    c.send();
    expect(c.problem()).toContain('at least one');
    c.add(PIPE);
    c.send();
    expect(sent).toHaveLength(0);
    c.set(0, 12);
    c.send();
    expect(sent[0][0]).toBe('/requests');
    expect(sent[0][1]).toMatchObject({ department: 'WATER', jobType: 'WATER_COMPLAINT', jobRef: 'WC-1', lines: [{ item: 'PIPE110', quantity: 12 }] });
    expect(c.said()).toContain('REQ-9');
  });
});

describe('Stores: buying', () => {
  const line = { lineNo: 1, code: 'PIPE110', name: 'PVC pipe', unit: 'm', quantity: 400, received: 200, waiting: 0, left: 200, due: [{ on: '2027-01-05', firstOn: '2027-01-05', quantity: 400 }] } as unknown as InvOrderLine;
  const got = { id: 'g1', lineNo: 1, code: 'PIPE110', name: 'PVC pipe', unit: 'm', ordered: 400, challan: 210, counted: 205, extra: 5, short: 5, accepted: 0, rejected: 0, needsDate: false, bin: null, lotNo: null, expiresOn: null } as unknown as InvReceiptLine;
  const purchase = (x: Partial<InvPurchase> = {}) => ({ purchaseNo: 'PUR-1', title: 'Pipes', state: 'DRAFT', stateText: 'Being prepared', value: 5000, estValue: 4000, askedAt: '2026-12-01', sentAt: null, decidedAt: null, orders: [], quotes: [], lines: [], missing: [], requests: [], papers: [], history: [],
    split: null, budget: null, minutes: null, committeeMembers: 3, neededBy: '2027-01-10', reason: 'Low', needs: 'COMMISSIONER', route: { code: 'DIRECT', name: 'Buy directly', why: 'Small', quotes: 1, proposed: 'DIRECT' }, can: {}, ...x }) as unknown as InvPurchase;

  it('reads what is to be bought from the address, and nothing else', () => {
    expect(linesOf('PIPE110:12.5,COUP:0,<b>:3')).toEqual([{ code: 'PIPE110', quantity: 12.5 }, { code: 'COUP', quantity: null }]);
    expect(linesOf(null)).toEqual([]);
    expect(titleFor(['Pipe', 'Tee', 'Tape'])).toBe('Pipe and 2 more');
    expect(titleFor([])).toBe('');
  });

  it('shows where a purchase and an order stand', () => {
    const now = (s: { state: string }[]) => s.findIndex((x) => x.state === 'now');
    expect(now(purchaseSteps(purchase()))).toBe(0);
    expect(now(purchaseSteps(purchase({ state: 'APPROVED' })))).toBe(2);
    expect(purchaseSteps(purchase({ state: 'REFUSED', sentAt: '2026-12-02' }))[1].state).toBe('stopped');
    expect(purchaseSteps(purchase({ state: 'ORDERED', orders: [{ orderNo: 'PO-1', state: 'DONE' }] as any })).every((s) => s.state === 'done')).toBe(true);
    const order = { state: 'DONE', orderedOn: '2026-12-01', dueOn: null, receipts: [{ receiptNo: 'G1', cameOn: '2026-12-05', state: 'INSPECTED', value: 100, bill: null }] } as unknown as InvOrder;
    expect(now(orderSteps(order, true))).toBe(3);
    expect(orderSteps(order, false).every((s) => s.state === 'done')).toBe(true);
    expect(orderSteps({ ...order, receipts: [{ ...order.receipts[0], bill: { status: 'PASSED' } }] } as any, true).every((s) => s.state === 'done')).toBe(true);
  });

  it('says what a count shows against the challan and the order', () => {
    expect(countSays({ l: line, challan: 200, counted: 200 })).toBe('');
    expect(countSays({ l: line, challan: 200, counted: 190 })).toBe('10\u00a0m less than the challan says');
    expect(countSays({ l: line, challan: 210, counted: 210 })).toBe('10\u00a0m more than was ordered: that goes back');
    expect(countSays({ l: line, challan: 200, counted: null })).toBe('');
  });

  it('accepts no more than was ordered, and asks why the rest is not', () => {
    const f = { l: got, accepted: 200, reason: '', lotNo: '', expiresOn: '', bin: '' };
    expect(inspectProblem(f)).toBe('');
    expect(inspectProblem({ ...f, accepted: 205 })).toBe('Enter 200\u00a0m or less');
    expect(inspectProblem({ ...f, accepted: 190 })).toBe('Say why 10\u00a0m was not accepted');
    expect(inspectProblem({ ...f, accepted: 190, reason: 'Cracked' })).toBe('');
    expect(inspectProblem({ ...f, l: { ...got, needsDate: true } })).toContain('last day');
  });

  it('prints an order with prices only for those who see them', () => {
    const x = { orderNo: 'PO-1', orderedOn: '2026-12-22', orderedBy: 'S. Padma', vendor: { name: 'Deccan' }, storeName: 'Central', percentAWeek: 0.5, mostPercent: 10, lines: [{ ...line, gstPercent: 18, rate: 10, amount: 4720 }] };
    const priced = paperOf('order', { ...x, amount: 4720 }), plain = paperOf('order', { ...x, amount: null });
    expect(priced.heads.length).toBe(6);
    expect(priced.rows[0].length).toBe(6);
    expect(plain.heads.length).toBe(3);
    expect(plain.rows[0].length).toBe(3);
    expect(plain.facts.some((f) => f.en.startsWith('Total'))).toBe(false);
  });

  it('gives every state a word', () => {
    for (const state of ['DRAFT', 'ASKED', 'APPROVED', 'ORDERED', 'REFUSED', 'CANCELLED']) expect(purchaseTag({ state, stateText: state } as any).text).toBeTruthy();
    for (const state of ['OPEN', 'PART', 'DONE', 'CLOSED', 'CANCELLED']) expect(orderTag({ state, stateText: state, lateDays: 0 } as any).text).toBeTruthy();
    expect(orderTag({ state: 'OPEN', stateText: 'Waiting', lateDays: 3 } as any).tone).toBe('problem');
    for (const state of ['COUNTED', 'INSPECTED', 'CANCELLED']) expect(receiptTag({ state, stateText: state, bill: null } as any).text).toBeTruthy();
  });

  function open<T>(cls: any, answer: any, no: string, post = vi.fn(() => of({ message: 'Done' }))) {
    TestBed.configureTestingModule({ imports: [cls], providers: [{ provide: InvService, useValue: { get: (p: string) => of(p.startsWith('/stores/') ? { bins: [] } : answer), post, delete: post, access: () => of(O) } }] });
    const f = TestBed.createComponent<any>(cls);
    f.componentRef.setInput('o', { ...O, can: [...O.can, 'goods.inspect'] });
    f.componentRef.setInput('no', no);
    f.detectChanges();
    return { f, x: f.componentInstance as T, el: f.nativeElement as HTMLElement, post };
  }

  it('asks why before a purchase is refused, or approved beyond the budget', () => {
    const budget = { account: 'Stores', function: 'Water', year: '2026-27', budget: 100, used: 100, free: 0, wanted: 5000, short: 5000 };
    const { x, el, post } = open<InvPurchaseComponent>(InvPurchaseComponent, purchase({ state: 'ASKED', sentAt: '2026-12-02', can: { decide: true } as any, budget: budget as any }), 'PUR-1');
    expect(el.textContent).toContain('Your decision');
    x.decide('no');
    x.decide('yes');
    expect(post).not.toHaveBeenCalled();
    x.over = 'The mains cannot wait for the next year';
    x.decide('yes');
    expect(post).toHaveBeenCalledWith('/purchases/PUR-1/decide', { approve: true, sendBack: false, note: null, overBudgetReason: 'The mains cannot wait for the next year' });
  });

  it('takes goods into stock only once each line is right', () => {
    const r = { receiptNo: 'GRN-1', orderNo: 'PO-1', vendorName: 'Deccan', store: 'CEN', state: 'COUNTED', stateText: 'To inspect', challanNo: 'C1', cameOn: '2026-12-29', inspectBy: '2027-01-01', lines: [got], papers: [], history: [], can: { inspect: true, sendBack: false, cancel: false } } as unknown as InvReceipt;
    const { x, el, post } = open<InvReceiptComponent>(InvReceiptComponent, r, 'GRN-1');
    expect(el.textContent).toContain('5\u00a0m more than was ordered');
    x.form[0].accepted = 180;
    x.save();
    expect(post).not.toHaveBeenCalled();
    x.form[0].reason = 'Cracked at the end';
    x.how = 'TESTED';
    x.save();
    expect(post).not.toHaveBeenCalled();
    x.lab = 'City laboratory';
    x.report = 'R-9';
    x.save();
    expect(post).toHaveBeenCalledWith('/receipts/GRN-1/inspect', expect.objectContaining({ how: 'TESTED', labName: 'City laboratory', lines: [expect.objectContaining({ lineId: 'g1', accepted: 180, reason: 'Cracked at the end' })] }));
  });

  it('never fills in the count: it has to be made', () => {
    const post = vi.fn(() => of({ receiptNo: 'GRN-2', message: 'Done' }));
    TestBed.configureTestingModule({ imports: [InvCountInComponent], providers: [{ provide: InvService, useValue: { get: () => of({ bins: [] }), post } }] });
    const f = TestBed.createComponent(InvCountInComponent);
    HTMLDialogElement.prototype.showModal ??= () => {};
    HTMLDialogElement.prototype.close ??= () => {};
    f.componentRef.setInput('order', { orderNo: 'PO-1', orderedOn: '2026-12-01', store: 'CEN', lines: [line, { ...line, lineNo: 2, left: 0 }] });
    f.componentRef.setInput('open', true);
    f.detectChanges();
    const x = f.componentInstance;
    expect(x.lines().map((c) => c.counted)).toEqual([null]);
    x.f.challanNo = 'CH-1';
    x.save();
    expect(x.problem()).toContain('at least one');
    x.lines()[0].challan = 200;
    x.save();
    expect(post).not.toHaveBeenCalled();
    x.lines()[0].counted = 198;
    x.save();
    expect(post).toHaveBeenCalledWith('/orders/PO-1/receipts', expect.objectContaining({ challanNo: 'CH-1', lines: [expect.objectContaining({ lineNo: 1, challanQty: 200, counted: 198 })] }));
  });
});

describe('Stores: looking after what there is', () => {
  const V = { regNo: 'TS03WT1102', name: 'Water tanker', meter: 'KM', normal: 4, lastReading: 52000, lastOn: '2026-12-01', cardNo: 'C-1', driver: null } as unknown as InvVehicle;
  const wrong = (a: Ask, v: Record<string, any>) => (a.rules?.(v) || []).filter(([bad]) => bad).map(([, key]) => key);

  it('compares fuel with what is normal, for a vehicle and for a machine', () => {
    expect(rateText('KM', 3.2)).toBe('3.2 km a litre');
    expect(rateText('HOURS', 4)).toBe('4 litres an hour');
    expect(rateText('KM', null)).toBe('');
    expect(offText(36.4)).toBe('36% more fuel than normal');
    expect(offText(-5)).toBe('5% less fuel than normal');
    expect(offText(0.2)).toBe('as normal');
    expect(vehicleTag({ isActive: true, odd: 2, perLitre: 3 }).text).toBe('2 fills to look into');
  });

  it('asks again when a meter goes back, unless it was changed', () => {
    const a = fillAsk(O, V), v = { how: 'CARD', reading: '51000', litres: 40 };
    expect(wrong(a, v)).toEqual(['reading']);
    expect(wrong(a, { ...v, newMeter: true })).toEqual([]);
    expect(wrong(a, { ...v, reading: '52400' })).toEqual([]);
    expect(wrong(a, { ...v, noReading: true })).toEqual([]);
    const sent = a.body!({ ...v, billNo: 'B-7', filledOn: '2026-12-20' }) as any;
    expect(sent.slipNo).toBe('B-7');
    expect('noReading' in sent || 'billNo' in sent).toBe(false);
    expect(sent.clientKey).toBeTruthy();
  });

  it('gives only what was entered, and asks why when it is more than is due', () => {
    const W = { workerNo: 'SE-1', name: 'K. Raju', gear: [{ item: 'BOOT', name: 'Gumboots', unit: 'pair', quantity: 1, months: 12, due: 1, free: 5, lastOn: null, nextOn: null }, { item: 'GLOVE', name: 'Gloves', unit: 'pair', quantity: 2, months: 1, due: 0, free: 9, lastOn: null, nextOn: '2027-01-10' }] } as unknown as InvWorker;
    const a = gearAsk(O, W), early = a.fields.find((f) => f.key === 'earlyBecause')!;
    expect(early.when!({ n0: 1, n1: 0 })).toBe(false);
    expect(early.when!({ n0: 1, n1: 2 })).toBe(true);
    expect(wrong(a, { n0: 0, n1: 0 })).toEqual(['n0']);
    expect((a.body!({ store: 'CEN', n0: 1, n1: 0 }) as any).lines).toEqual([{ item: 'BOOT', quantity: 1 }]);
  });

  it('puts a tool that is late or not paid for first', () => {
    expect(toolTag({ state: 'OUT', stateText: 'Lent', late: 3, owed: null }).text).toBe('3 days late');
    const settle = (may: object) => recoverAsk({ worker: 'S. Naveen', name: 'Wrench', toolNo: 'TL-1', loanNo: 'LN-1', owed: 1150, may } as unknown as InvTool).fields;
    expect(settle({ receive: true, waive: false })[0].options!.map((x) => x.value)).toEqual(['PAY', 'CASH']);
    expect(settle({ receive: false, waive: true })[0].options!.map((x) => x.value)).toEqual(['WAIVED']);
    expect(settle({ receive: false, waive: true })[1].label).toBe('Why it is waived');
    expect(toolTag({ state: 'LOST', stateText: 'Reported lost', late: 5, owed: null }).text).toBe('Reported lost');
    expect(toolTag({ state: 'GONE', stateText: 'Written off', late: 0, owed: 1150 }).text).toBe('Money to recover');
    expect(toolTag({ state: 'IN', stateText: 'In the store', late: 0, owed: null }).tone).toBe('done');
  });

  it('keeps a store’s keeper from making its yearly check', () => {
    const setup = { people: [{ value: 'keeper', text: 'B. Ramesh', keeps: ['CEN'], keeper: true }, { value: 'acct', text: 'Accountant', keeps: [], keeper: false }], stores: [{ code: 'CEN', name: 'Central', due: 4, yearlyOn: null }, { code: 'WGL', name: 'Zone', due: 0, yearlyOn: null }] };
    const a = countAsk(O, { get: () => of(setup), post: () => of(null) } as any);
    a.fields.find((f) => f.key === 'store')!.load!().subscribe();
    expect(wrong(a, { kind: 'YEARLY', store: 'CEN', counter: 'keeper' })).toEqual(['counter']);
    expect(wrong(a, { kind: 'YEARLY', store: 'CEN', counter: 'acct' })).toEqual([]);
    expect(wrong(a, { kind: 'CYCLE', store: 'WGL' })).toEqual(['store']);
    expect(wrong(a, { kind: 'SPOT', store: 'CEN' })).toEqual(['category']);
    expect((a.body!({ kind: 'SPOT', store: 'CEN', bin: 'a1', items: ' boot, glove ,' }) as any).items).toEqual(['BOOT', 'GLOVE']);
  });

  it('lists a count shelf by shelf, with loose stock last', () => {
    const l = (id: string, bin: string | null) => ({ id, bin, binName: null }) as InvCountLine;
    expect(shelvesOf([l('1', null), l('2', 'A10'), l('3', 'A2'), l('4', 'A10')]).map((s) => [s.bin, s.lines.length])).toEqual([['A2', 1], ['A10', 2], [null, 1]]);
  });

  it('never auctions what is dangerous, and holds the board and the price to the rules', () => {
    const X = { disposalNo: 'DSP-1', title: 'Old pumps', state: 'ASKED', way: 'AUCTION', bookValue: 9000, askedAt: '2026-12-20T05:00:00Z', board: [], items: [{ lineNo: 1, name: 'Pump', quantity: 1, unit: 'nos', bookValue: 9000, reserve: 5000, noAuction: false }] } as unknown as InvDisposal;
    expect(waysFor([{ noAuction: true }]).map((w) => w.value)).toEqual(['RECYCLER', 'DESTROY']);
    const a = boardAsk(X, 3), yes = { approve: 'yes', metOn: '2026-12-21', way: 'AUCTION', members: [{ name: 'A', post: 'B' }], r1: '5000' };
    expect(wrong(a, yes)).toEqual(['members']);
    expect(wrong(a, { approve: 'no', note: '' })).toEqual(['note']);
    expect((a.body!(yes) as any).lines).toEqual([{ lineNo: 1, reserve: '5000' }]);
    expect((a.body!({ ...yes, way: 'DESTROY' }) as any).lines).toEqual([]);
    expect(soldAsk({ ...X, metOn: '2026-12-21' }).fields.find((f) => f.key === 'a1')!.min).toBe(5000);
    expect(bookOf({ x: { each: 33.335 }, quantity: 3 })).toBe(100.01);
  });
});

describe('Stores: the report', () => {
  const R = {
    from: '2026-11-01', to: '2026-12-30', months: [{ month: '2026-12', text: 'Dec 2026', bought: 100, given: 40, worth: 560 }],
    value: { now: 560, items: 2, atStart: 500, given: 40, bought: 100, byKind: [{ code: 'P', name: 'Pipes', value: 560, items: 2 }], byStore: [], byDepartment: [] },
    out: { now: 1, vitalNow: 0, ranOut: 1, watched: 3, items: [{ code: 'A', name: 'Bulb', need: 'E', days: null, outNow: true, onOrder: 0, unit: 'no.' }] }, slow: { after: 180, count: 0, value: 0, items: [] },
    requests: { departments: [{ code: 'W', name: 'Water', asked: 2, given: 0, inTime: 0, late: 0, waiting: 2, percent: null }] },
    buying: { routes: [], gemPercent: null, deliveries: 0, onTimePercent: null, penalty: 0 }, checks: { stores: [], lines: 0, agreePercent: null, difference: 0 }, disposal: { ways: [] },
    fuel: { vehicles: [{ regNo: 'TS 03', name: 'Tanker', meter: 'KM', normal: 4, perLitre: 3, offPercent: 33.3, litres: 90, amount: 8000, odd: 1 }, { regNo: 'P 1', name: 'Pump', meter: 'HOURS', normal: 2, perLitre: 2, offPercent: 0, litres: 10, amount: 900, odd: 0 }] },
  } as unknown as InvReport;

  it('shows a share nobody can work out as a dash, and none as none', () => {
    expect([percentText(null), percentText(undefined), percentText(0), percentText(50)]).toEqual(['–', '–', '0%', '50%']);
  });

  it('writes every figure to a line of the file, and leaves out what is not known', () => {
    const rows = reportRows(R), of = (name: string) => Object.fromEntries(rows.filter((x) => x.name === name).map((x) => [x.measure, x.value]));
    expect(of('Dec 2026')).toEqual({ 'Bought (₹)': 100, 'Given out (₹)': 40, 'Worth at its end (₹)': 560 });
    expect(of('Bulb')).toEqual({ 'None to give today': 'Yes' });
    expect(of('Water')).toEqual({ Asked: 2, Given: 0, Waiting: 2, Late: 0 });
    expect(of('Tanker, TS 03')['Kilometres a litre']).toBe(3);
    expect(of('Pump, P 1')).toEqual({ Litres: 10, 'Cost (₹)': 900, 'Litres an hour': 2, 'More than normal (%)': 0 });
  });
});
