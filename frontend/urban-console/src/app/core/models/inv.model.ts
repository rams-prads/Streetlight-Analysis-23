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
