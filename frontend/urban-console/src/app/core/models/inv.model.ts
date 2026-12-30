/** Inventory and Stores (Module 17), as its API answers. Quantities are numbers with up to three places; amounts are rupees. */
export interface InvChoice { value: string; text: string }
export interface InvNamed { code: string; name: string }
export interface InvStoreChoice extends InvNamed { kind: string; mine: boolean; latitude: number | null; longitude: number | null }

export interface InvOptions {
  can: string[];
  username: string;
  wards: { id: string; number: number; name: string }[];
  stores: InvStoreChoice[];
  storeKinds: InvChoice[];
  jobTypes: InvChoice[];
  categories: InvNamed[];
  units: string[];
  departments: (InvNamed & { mine: boolean })[];
  /** Who can be put in charge of a store; only for those who open stores. */
  keepers?: InvChoice[];
}

export interface InvPage<T> { items: T[]; total: number; skip: number; limit: number; counts?: Record<string, number> }
export interface InvEvent { text: string; at: string; actor?: string }

export type InvStanding = 'OUT' | 'LOW' | 'REORDER' | 'OK' | 'OVER';

export interface InvItem {
  code: string;
  name: string;
  nameTe: string | null;
  unit: string;
  category: string;
  categoryName: string;
  isAsset: boolean;
  shelfDays: number | null;
  hazardous: boolean;
  careNote: string | null;
  gemCategory: string | null;
  hsn: string | null;
  need: 'V' | 'E' | 'D';
  minQty: number;
  reorderQty: number;
  maxQty: number;
  leadDays: number;
  gstPercent: number;
  isActive: boolean;
  held: number; // everywhere, set apart and on the way included
  kept: number; // aside for requests
  /** Tools with a number of their own, lent out one by one; not part of `free`. */
  numbered?: number;
  free: number;
  onOrder: number;
  standing: InvStanding;
  lastsDays: number | null;
  rate: number;
  lastMoveAt: string | null;
  /** Only for those who may see what stock is worth. */
  value?: number;
  unitCost?: number;
}

export interface InvLot { id: string; bin: string | null; lotNo: string | null; expiresOn: string | null; daysLeft: number | null; quantity: number; since: string; state: 'GOOD' | 'LOCKED'; lockedFor: string | null }
export interface InvStockRow extends InvLot { item: string; name: string; nameTe: string | null; unit: string; hazardous: boolean; store: string; storeName: string; canWork: boolean }
export interface InvItemStore extends InvNamed { kind: string; latitude: number | null; longitude: number | null; usable: number; onHand: number; held: number; free: number; lots: InvLot[] }
export interface InvMove { number: number; on: string; at: string; kind: string; kindText: string; store: string; storeCode: string; bin: string | null; lotNo: string | null; quantity: number; value?: number; refType: string | null; refNo: string | null; jobRef: string | null; department: string | null; note: string | null; by: string; item?: string; name?: string; unit?: string }

export interface InvItemDetail extends InvItem {
  stores?: InvItemStore[];
  onTheWay?: number;
  use?: { month: string; quantity: number }[];
  moves?: InvMove[];
  history?: InvEvent[];
  buying?: InvItemBuying;
}

export interface InvStore extends InvNamed {
  kind: string;
  kindText: string;
  wardId: string | null;
  wardNumber: number | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
  keepers: string[];
  keeperNames: string[];
  phone: string | null;
  jobRef: string | null;
  isActive: boolean;
  items?: number;
  setApart?: number;
  shelves?: number;
  value?: number;
  bins?: { code: string; name: string | null; isActive: boolean; items: number }[];
  withoutShelf?: number;
  history?: InvEvent[];
}

export type InvRequestState = 'ASKED' | 'WAITING' | 'PART' | 'READY' | 'GIVEN' | 'REFUSED' | 'CANCELLED';
export interface InvRequestRow {
  requestNo: string;
  department: string;
  departmentName: string;
  jobType: string;
  jobTypeText: string;
  jobRef: string | null;
  jobTitle: string | null;
  wardNumber: number | null;
  latitude: number | null;
  longitude: number | null;
  neededBy: string;
  urgent: boolean;
  store: string | null;
  storeName: string | null;
  state: InvRequestState;
  stateText: string;
  needs: 'DEPARTMENT' | 'COMMISSIONER';
  estValue?: number;
  dueOn: string | null;
  late: boolean;
  askedBy: string;
  askedAt: string;
  items: string[];
  mine: boolean;
}

export interface InvRequestLine {
  lineNo: number;
  item: string;
  name: string;
  nameTe: string | null;
  unit: string;
  hazardous: boolean;
  careNote: string | null;
  asked: number;
  approved: number;
  given: number;
  toBuy: number;
  purchaseNo: string | null;
  held: { store: string; name: string; quantity: number }[];
  where: { store: string; name: string; metres: number | null; free: number }[];
  estValue?: number;
}

export interface InvRequest extends InvRequestRow {
  lines: InvRequestLine[];
  slips: { slipNo: string; store: string; givenTo: string; givenOn: string; givenBy: string; lines: number }[];
  cost: number | null;
  steps: { name: string; at: string | null; state: 'done' | 'now' | 'next' | 'stopped' }[];
  history: InvEvent[];
  note?: string | null;
  decidedBy: string | null;
  decidedAt: string | null;
  decideNote: string | null;
  may: { decide: boolean; give: boolean; cancel: boolean };
  stores: { code: string; name: string; metres: number | null }[];
}

export interface InvQueue { page: string; view: string | null; text: string; count: number; late: number }
export interface InvHome { queues: InvQueue[]; short: InvItem[]; counts: Record<string, number>; expiring: number; setApart: number; inStock: number; value?: number }
export interface InvNamedValue { code: string; name: string; value: number }
export interface InvReport {
  from: string; to: string; months: { month: string; text: string; bought: number; given: number; worth: number }[];
  value: { now: number; items: number; atStart: number; given: number; bought: number; byKind: (InvNamedValue & { items: number })[]; byStore: InvNamedValue[]; byDepartment: InvNamedValue[] };
  /** `days`: how many of these days ended with none at all; null when it was never in stock. */
  out: { now: number; vitalNow: number; ranOut: number; watched: number; items: { code: string; name: string; need: 'V' | 'E' | 'D'; days: number | null; outNow: boolean; onOrder: number; unit: string }[] };
  slow: { after: number; count: number; value: number; items: { code: string; name: string; held: number; unit: string; value: number; lastGiven: string | null }[] };
  requests: { asked: number; given: number; inTime: number; late: number; waiting: number; refused: number; inTimePercent: number | null; days: number | null; fullPercent: number | null;
    departments: { code: string; name: string; asked: number; given: number; inTime: number; late: number; waiting: number; percent: number | null }[] };
  buying: { orders: number; value: number; gemValue: number; gemPercent: number | null; routes: (InvNamedValue & { gem: boolean; orders: number })[]; deliveries: number; lateDeliveries: number; onTimePercent: number | null; penalty: number; lateNow: number };
  fuel: { litres: number; amount: number; extraLitres: number; toLookInto: number; lookedInto: number; offBy: number;
    vehicles: { regNo: string; name: string; meter: 'KM' | 'HOURS'; normal: number; perLitre: number | null; offPercent: number | null; litres: number; amount: number; odd: number }[] };
  checks: { stores: { code: string; name: string; yearlyOn: string | null; thisYear: boolean; due: number }[]; checked: number; lines: number; differ: number; agreePercent: number | null; difference: number; open: number; late: number };
  disposal: { count: number; earned: number; worth: number; ways: { code: string; name: string; count: number; earned: number; worth: number }[]; beforeBoard: number; toSell: number; toLeave: number };
  wrong: string[];
  finance: { on: boolean; items: number; notLinked: number; differences: { code: string; name: string; unit: string; here: number; there: number; valueHere: number; valueThere: number }[] };
}
export interface InvScan { kind: 'ITEM' | 'SHELF' | 'REQUEST' | 'SLIP' | 'TRANSFER' | 'TOOL' | 'PURCHASE' | 'ORDER' | 'RECEIPT'; code: string; name: string; store?: string; unit?: string }

// ---- buying ----------------------------------------------------------------------------------------------------------------------

export interface InvVendorRecord { orders: number; deliveries: number; late: number; refused: number }
export interface InvToBuy {
  code: string; name: string; unit: string; category: string; need: 'V' | 'E' | 'D'; free: number; onOrder: number; beingBought: number; waiting: number; requests: number; reorderQty: number; maxQty: number;
  standing: InvStanding; lastsDays: number | null; suggested: number; price: number; value: number; onGem: boolean; contract: { contractNo: string; vendorName: string; validTo: string } | null;
}
export interface InvLevels { min: number; reorder: number; max: number }
export interface InvLevelRow {
  code: string; name: string; unit: string; need: 'V' | 'E' | 'D'; rank: 'A' | 'B' | 'C'; spent: number; aMonth: number; leadDays: number; leadIsReal: boolean; now: InvLevels; new: InvLevels; change: boolean; levelsOn: string | null;
}
export interface InvBudget { account?: string; function?: string; year?: string; budget: number; used: number; free: number; wanted?: number; short?: number; problem?: string }

export interface InvPlanRow { department: string; departmentName: string; code: string; name: string; unit: string; used: number; quantity: number; rate: number; value: number; ordered: number; note: string | null }
export interface InvPlan extends InvPage<InvPlanRow> {
  year: string; state: 'DRAFT' | 'SENT' | 'APPROVED'; growthPercent: number; value: number; ordered: number; outside: number; budget: InvBudget | null;
  groups: { department: string; departmentName: string; head: string | null; function: string | null; value: number }[];
  madeBy: string; madeAt: string; sentAt: string | null; decidedBy: string | null; decidedAt: string | null; decideNote: string | null; history: InvEvent[]; can: { change: boolean; decide: boolean };
}

export type InvPurchaseState = 'DRAFT' | 'ASKED' | 'APPROVED' | 'ORDERED' | 'REFUSED' | 'CANCELLED';
export interface InvPurchaseLine { lineNo: number; code: string; name: string; unit: string; quantity: number; spec: string | null; estRate: number; estValue: number; gstPercent: number }
export interface InvOffer {
  id: string; vendorId: string | null; vendorName: string; verified: boolean; record: InvVendorRecord | null; maker: string | null; reference: string | null; quotedOn: string; validUntil: string | null; deliveryDays: number;
  accepted: boolean; refusal: string | null; total: number; over: number | null; lowest: boolean; chosen: boolean; file: string | null; byContract: boolean; lines: { lineNo: number; rate: number; gstPercent: number; withTax: number }[];
}
export interface InvPurchase {
  purchaseNo: string; title: string; reason: string; store: string | null; storeName: string | null; neededBy: string; onGem: boolean; estValue: number; value: number | null; state: InvPurchaseState; stateText: string;
  needs: 'OFFICER' | 'COMMISSIONER'; askedBy: string; askedAt: string; sentAt: string | null; decidedBy: string | null; decidedAt: string | null; decideNote: string | null; overBudgetReason: string | null;
  route: { code: string; name: string; why: string; quotes: number; minutes: boolean; tender: boolean; makers: boolean; proposed: string; proposedName: string; proposedWhy: string; reason: string | null; reference: string | null;
    basis: string; splitReason: string | null; fewQuotesReason: string | null };
  routes: { value: string; text: string; why: string }[];
  split: { days: number; with: { purchaseNo: string; title: string; on: string; value: number; state: string }[]; total: number; route: string } | null;
  lines: InvPurchaseLine[]; quotes: InvOffer[]; choiceReason: string | null; minutes: { metOn: string; text: string; members: { name: string; post: string }[] } | null; committeeMembers: number; budget: InvBudget | null;
  missing: { where: 'route' | 'offers' | 'minutes' | 'split' | 'budget'; text: string }[]; orders: { orderNo: string; state: string }[]; requests: { requestNo: string; job: string; neededBy: string }[];
  papers: { ref: string; title: string }[]; history: InvEvent[]; terms: { percentAWeek: number; mostPercent: number }; can: { change: boolean; send: boolean; decide: boolean; order: boolean; cancel: boolean };
}

export interface InvBillLink { id: string; billNo: string; status: string; statusText: string; invoiceNo: string | null; gross: number }
export interface InvOrderLine {
  lineNo: number; code: string; name: string; unit: string; spec: string | null; shelfDays: number | null; careNote: string | null; quantity: number; received: number; waiting: number; left: number; gstPercent: number; rate: number | null; amount: number | null;
  due: { on: string; firstOn: string; quantity: number }[];
}
export interface InvOrder {
  orderNo: string; purchaseNo: string; title: string; orderedOn: string; orderedBy: string; route: string; gemNo: string | null; reference: string | null;
  vendor: { name: string; number: string; address: string | null; gstin: string | null; mobile: string | null }; store: string; storeName: string; storeAddress: string | null; storePhone: string | null; amount: number | null;
  commitmentNo: string | null; released: boolean; terms: string | null; percentAWeek: number; mostPercent: number; state: 'OPEN' | 'PART' | 'DONE' | 'CLOSED' | 'CANCELLED'; stateText: string; closeReason: string | null; dueOn: string | null;
  lateDays: number; lines: InvOrderLine[]; receipts: { receiptNo: string; cameOn: string; challanNo: string; state: string; value: number | null; penalty: number | null; lateDays: number; bill: InvBillLink | null; toBill: boolean }[]; history: InvEvent[];
  can: { receive: boolean; remind: boolean; extend: boolean; cancel: boolean; close: boolean };
}
export interface InvReceiptLine {
  id: string; lineNo: number; code: string; name: string; unit: string; spec: string | null; careNote: string | null; needsDate: boolean; ordered: number; challan: number; counted: number; extra: number; short: number; accepted: number; rejected: number;
  reason: string | null; lotNo: string | null; expiresOn: string | null; bin: string | null; value: number | null;
}
export interface InvReceipt {
  receiptNo: string; orderNo: string; purchaseNo: string; vendorName: string; store: string; storeName: string; challanNo: string; challanOn: string; cameOn: string; vehicleNo: string | null; state: 'COUNTED' | 'INSPECTED' | 'CANCELLED';
  stateText: string; inspectBy: string; late: boolean; receivedBy: string; receivedAt: string; inspectedBy: string | null; inspectedAt: string | null; how: 'LOOKED' | 'TESTED' | null; labName: string | null; labReport: string | null;
  note: string | null; value: number | null; gst: number | null; penalty: number | null; lateDays: number; percentAWeek: number; mostPercent: number; sentBackOn: string | null; sentBackNote: string | null; cancelReason: string | null;
  bill: InvBillLink | null; toBill: boolean; lines: InvReceiptLine[]; papers: { ref: string; title: string }[]; history: InvEvent[]; can: { inspect: boolean; cancel: boolean; sendBack: boolean };
}
/** What an item's page says of its buying. */
export interface InvItemBuying {
  coming: { orderNo: string; vendorName: string; quantity: number; dueOn: string | null; late: boolean }[];
  prices: { on: string; vendorName: string; orderNo: string; price: number; quantity: number }[];
  contracts: { id: string; contractNo: string; vendorName: string; withTax: number; validTo: string; state: string }[];
}

// ---- looking after it: expiry, fuel, workers and their gear, tools, counts, disposal -------------------------------------------------

type InvPaperRef = { ref: string; title: string };
export interface InvExpiryRow extends InvStockRow { aMonth: number; over: number | null; overValue: number | null; waits: number }

export interface InvVehicleRow {
  regNo: string; name: string; kind: string; kindText: string; department: string; departmentName: string; fuel: string; fuelName: string; meter: 'KM' | 'HOURS'; normal: number; tankLitres: number; cardNo: string | null; monthLimit: number | null;
  driver: string | null; followed: boolean; isActive: boolean; litres: number; amount: number | null; run: number; perLitre: number | null; offPercent: number | null; odd: number; lastOn: string | null;
}
export interface InvFill {
  fillNo: string; filledOn: string; how: 'CARD' | 'COUPON' | 'STORE'; howText: string; couponNo: string | null; slipNo: string | null; pump: string | null; store: string | null; litres: number; amount: number | null; fullTank: boolean;
  reading: number | null; newMeter: boolean; run: number | null; burnt: number | null; trackedKm: number | null; perLitre: number | null; offPercent: number | null; odd: string[]; state: 'FINE' | 'ODD' | 'LOOKED'; outcome: string | null;
  outcomeText: string | null; lookedNote: string | null; lookedBy: string | null; lookedAt: string | null; driver: string | null; givenBy: string; papers: InvPaperRef[]; mayLook: boolean; mayUndo: boolean;
}
export type InvFillRow = Omit<InvFill, 'papers' | 'mayLook' | 'mayUndo'> & { regNo: string; vehicle: string; meter: 'KM' | 'HOURS'; normal: number };
export interface InvVehicle extends Omit<InvVehicleRow, 'litres' | 'amount' | 'run' | 'perLitre' | 'offPercent' | 'odd'> {
  waterVehicle: string | null; fills: InvFill[]; lastReading: number | null; offBy: number; months: { month: string; litres: number; run: number; perLitre: number | null }[]; history: InvEvent[]; may: { fill: boolean; change: boolean };
}

export interface InvWorkerRow {
  workerNo: string; name: string; kind: string | null; kindText: string | null; department: string; departmentName: string; ward: number | null; wardId: string | null; mobile: string | null; sizes: string | null; joinedOn: string; leftOn: string | null;
  due: { item: string; name: string; unit: string; quantity: number }[]; nextOn: string | null; tools: number;
}
export interface InvWorkerGear { item: string; name: string; unit: string; quantity: number; months: number; due: number; lastOn: string | null; nextOn: string | null; free: number }
export interface InvGiven { item: string; name: string; unit: string; gearNo: string; quantity: number; value: number | null; givenOn: string; dueAgainOn: string; earlyBecause: string | null; store: string; givenBy: string }
export interface InvWorkerLoan { item: string; name: string; unit: string; loanNo: string; toolNo: string; lentOn: string; dueOn: string; returnedOn: string | null; state: 'OUT' | 'BACK' | 'LOST'; damaged: boolean; recover: number | null; recoveredOn: string | null; late: boolean }
export interface InvWorker extends InvWorkerRow { gear: InvWorkerGear[]; given: InvGiven[]; loans: InvWorkerLoan[]; history: InvEvent[]; may: { gear: boolean; tools: boolean; change: boolean } }

export interface InvToolRow {
  toolNo: string; item: string; name: string; unit: string; serialNo: string | null; store: string; storeName: string; bin: string | null; price: number | null; state: 'IN' | 'OUT' | 'REPAIR' | 'LOST' | 'SELL' | 'GONE'; stateText: string;
  condition: string | null; seenOn: string | null; worker: string | null; workerNo: string | null; loanNo: string | null; lentOn: string | null; dueOn: string | null; late: number; owed: number | null;
}
export interface InvToolLoan {
  loanNo: string; worker: string; workerNo: string; jobRef: string | null; lentOn: string; dueOn: string; lentBy: string; returnedOn: string | null; damaged: boolean; note: string | null; state: 'OUT' | 'BACK' | 'LOST'; recover: number | null;
  recoveredOn: string | null; recoveredText: string | null; recoveredRef: string | null;
}
export interface InvTool extends InvToolRow {
  seenBy: string | null; correctionNo: string | null; loans: InvToolLoan[]; papers: InvPaperRef[]; history: InvEvent[];
  may: { lend: boolean; return: boolean; repaired: boolean; lost: boolean; seen: boolean; unnumber: boolean; recovered: boolean; receive: boolean; waive: boolean };
}

export type InvCountState = 'OPEN' | 'COUNTED' | 'SETTLING' | 'DONE' | 'STOPPED';
export interface InvCountRow {
  countNo: string; kind: 'YEARLY' | 'CYCLE' | 'SPOT'; kindText: string; store: string; storeName: string; what: string; dueOn: string; late: boolean; counter: string | null; state: InvCountState; stateText: string; lines: number; counted: number;
  differences: number | null; value: number | null; plannedBy: string; plannedAt: string; countedBy: string | null; countedAt: string | null; doneAt: string | null; stopReason: string | null; mayCount: boolean;
}
/** What the books say is empty until the count is handed in, so that nobody counts to a number. */
export interface InvCountLine {
  id: string; lineNo: number; item: string; name: string; nameTe: string | null; unit: string; bin: string | null; binName: string | null; lotNo: string | null; expiresOn: string | null; apart: boolean; foundExtra: boolean; counted: number | null;
  countedBy: string | null; times: number; again: boolean; note: string | null; recorded: number | null; difference: number | null; value: number | null; reason: string | null; correctionNo: string | null; correctionState: 'ASKED' | 'APPROVED' | 'REFUSED' | null;
}
export interface InvCount extends InvCountRow { items: InvCountLine[]; history: InvEvent[]; may: { count: boolean; settle: boolean; stop: boolean } }
export interface InvCountSetup { people: { value: string; text: string; keeps: string[]; keeper: boolean }[]; stores: { code: string; name: string; due: number; yearlyOn: string | null }[] }

export type InvWay = 'AUCTION' | 'RECYCLER' | 'DESTROY';
export interface InvDisposalRow {
  disposalNo: string; title: string; why: string; whyText: string; way: InvWay; wayText: string; state: 'ASKED' | 'APPROVED' | 'SOLD' | 'DONE' | 'REFUSED' | 'STOPPED'; stateText: string; lines: number; bookValue: number; reserve: number;
  amount: number | null; cost: number | null; askedBy: string; askedAt: string; buyer: string | null; soldOn: string | null; leftOn: string | null;
}
type InvVoucherRef = { no: string; state: string } | null;
export interface InvDisposalLine {
  lineNo: number; kind: 'STOCK' | 'TOOL' | 'ASSET'; no: string; name: string; unit: string | null; quantity: number; place: string | null; lotNo: string | null; expiresOn: string | null; bookValue: number; reserve: number; soldFor: number | null;
  cost: number | null; voucher: InvVoucherRef; noAuction: boolean;
}
export interface InvDisposal extends InvDisposalRow {
  reason: string; items: InvDisposalLine[]; board: { name: string; post: string }[]; metOn: string | null; decidedBy: string | null; decidedAt: string | null; decideNote: string | null; saleRef: string | null; buyerPermit: string | null;
  permitUntil: string | null; soldBy: string | null; paidRef: string | null; paidOn: string | null; vehicleNo: string | null; certificateNo: string | null; doneBy: string | null; stopReason: string | null; voucher: InvVoucherRef; papers: InvPaperRef[];
  history: InvEvent[]; may: { decide: boolean; sell: boolean; leave: boolean; stop: boolean };
}
export interface InvDisposalChoice { stockId?: string; toolNo?: string; assetId?: string; name: string; code: string; unit: string | null; place: string | null; lotNo?: string | null; expiresOn?: string | null; apart: boolean; free: number; each: number; noAuction: boolean }
export interface InvDisposalSetup { why: InvChoice[]; ways: InvChoice[]; boardMembers: number; assets: boolean }
