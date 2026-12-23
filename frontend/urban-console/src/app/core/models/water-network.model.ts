/** Water's network and its running: zones and DMAs, supply, losses, quality, tankers and desludging (SRS WTR-FR-001, 022 to 027, 031, 034). */

export interface AreaBrief { id: string; code: string; name: string; kind?: 'ZONE' | 'DMA' }
export interface WardBrief { wardNumber: number; wardName: string }
export interface GeoShape { type: string; coordinates: any }

export interface WaterArea extends AreaBrief {
  kind: 'ZONE' | 'DMA';
  parent: AreaBrief | null;
  wardIds: string[];
  wards: WardBrief[];
  hasOutline: boolean;
  isApproximate: boolean;
  isActive: boolean;
  connections: number;
  metered: number;
  bulkMeters: number;
  dmas: number;
  boundary?: GeoShape | null;
}

export type AssetKind = 'PIPE' | 'VALVE' | 'BULK_METER' | 'SAMPLING_POINT' | 'HYDRANT' | 'RESERVOIR' | 'FILLING_POINT' | 'PLANT' | 'SEWER_LINE' | 'MANHOLE';
export type AssetStatus = 'WORKING' | 'NOT_WORKING' | 'RETIRED';

export interface WaterAssetKind { kind: AssetKind; nameEn: string; nameTe: string; count: number; notWorking: number }

export interface WaterAsset {
  assetNo: string;
  kind: AssetKind;
  kindEn: string;
  kindTe: string;
  name: string;
  wardId: string | null;
  wardNumber: number | null;
  wardName: string | null;
  dma: AreaBrief | null;
  pressureZone: AreaBrief | null;
  latitude: number;
  longitude: number;
  line: GeoShape | null;
  sizeMm: number | null;
  material: string | null;
  laidYear: number | null;
  lengthM: number | null;
  status: AssetStatus;
  statusNote: string | null;
  checkedOn: string | null;
  checkedBy: string | null;
  intoArea: AreaBrief | null;
  fromArea: AreaBrief | null;
  sampleEveryDays: number | null;
}

export type FaultKind = 'LEAK' | 'BURST' | 'ILLEGAL';

export interface WaterFault {
  faultNo: string;
  kind: FaultKind;
  foundBy: string;
  status: string;
  open: boolean;
  complaintNo: string | null;
  caseNo: string | null;
  dueAt: string | null;
  late: boolean;
  assignedTo: string | null;
  description: string | null;
  address: string | null;
  latitude: number;
  longitude: number;
  wardNumber: number | null;
  wardName: string | null;
  dma: AreaBrief | null;
  pipe: { assetNo: string; name: string; distanceM: number | null } | null;
  driveNo: string | null;
  loggedBy: string;
  loggedAt: string;
  closedAt: string | null;
}

export interface WaterNetworkMap { areas: WaterArea[]; assets: WaterAsset[]; faults: WaterFault[] }

/** Where a connection sits on the network. */
export interface ConnectionPlace {
  dma: AreaBrief | null;
  pressureZone: AreaBrief | null;
  how: 'MAP' | 'WARD' | 'STAFF' | 'NONE';
  serves: 'UNIT' | 'BUILDING';
  buildingName: string | null;
  unitsInBuilding: number;
}

export interface SupplyRow { weekdays: number[]; from: string; to: string }
export interface NextSupply { startsAt: string; endsAt: string; now: boolean }

export interface SupplyTimes {
  area: AreaBrief & { kind: 'ZONE' | 'DMA' };
  pressureZone: AreaBrief | null;
  rows: SupplyRow[];
  text: string;
  note: string | null;
  fromZone: boolean;
  fromDate: string | null;
  publishedBy: string | null;
  publishedAt: string | null;
  told: number | null;
  next: NextSupply | null;
  coming: { rows: SupplyRow[]; text: string; fromDate: string } | null;
}

export interface WaterShutdown {
  shutdownNo: string;
  areas: AreaBrief[];
  wards: WardBrief[];
  startsAt: string;
  endsAt: string;
  reason: string;
  shortNotice: string | null;
  status: 'PLANNED' | 'OVER' | 'CANCELLED';
  state: 'COMING' | 'NOW' | 'NOT_CLOSED' | 'OVER' | 'CANCELLED';
  told: number;
  changes: any[];
  createdBy: string;
  createdAt: string;
  closedBy: string | null;
  closedAt: string | null;
}

/** What a consumer sees about their own supply. */
export interface CitizenSupply {
  area: AreaBrief | null;
  rows: SupplyRow[];
  note: string | null;
  next: NextSupply | null;
  shutdowns: { shutdownNo: string; startsAt: string; endsAt: string; reason: string }[];
  lastTest: { takenAt: string; passed: boolean; sampleNo: string } | null;
}

export interface BulkMeterMonth {
  assetNo: string;
  name: string;
  status: AssetStatus;
  intoArea: AreaBrief | null;
  fromArea: AreaBrief | null;
  totalKl: string;
  daysRead: number;
  daysMissing: number;
  days: { day: string; kl: string; source: 'METER' | 'SCADA'; by: string }[];
}

export interface UnbilledUse { id: string; area: AreaBrief; month: string; use: string; useEn: string; kl: string; note: string | null; by: string; at: string }

export interface WaterBalance {
  area: AreaBrief;
  kind: 'ZONE' | 'DMA';
  pressureZone: AreaBrief | null;
  month: string;
  inflowKl: string | null;
  daysRead: number;
  days: number;
  meteredKl: string;
  unmeteredKl: string;
  unbilledKl: string;
  lossKl: string | null;
  lossPercent: number | null;
  high: boolean;
  checkMeters: boolean;
  missing: 'NO_METER' | 'NO_BILLS' | null;
  connections: number;
  billedConnections: number;
  driveNo: string | null;
  computedAt: string;
}

export interface CityBalance { month?: string; inflowKl: string; lossKl: string; lossPercent: number | null; dmas: number; ofDmas: number }

export interface WaterDrive {
  driveNo: string;
  area: AreaBrief;
  month: string | null;
  lossPercent: number | null;
  crewId: string | null;
  crewName: string | null;
  dueOn: string;
  late: boolean;
  note: string | null;
  status: 'OPEN' | 'DONE';
  findings: string | null;
  leaks: number;
  illegal: number;
  startedBy: string;
  startedAt: string;
  doneBy: string | null;
  doneAt: string | null;
}

export interface QualityTest { code: string; en: string; te: string; unit: string; low: number | null; high: number | null; required: boolean; limitText: string }

export interface SamplingPoint {
  pointNo: string;
  name: string;
  latitude: number;
  longitude: number;
  wardNumber: number | null;
  wardName: string | null;
  dma: AreaBrief | null;
  everyDays: number;
  nextOn: string;
  due: boolean;
  last: { sampleNo: string; takenAt: string; status: SampleStatus; incidentNo: string | null } | null;
}

export type SampleStatus = 'AT_LAB' | 'PASSED' | 'FAILED';

export interface WaterSample {
  sampleNo: string;
  pointNo: string;
  pointName: string;
  wardNumber: number | null;
  wardName: string | null;
  dma: AreaBrief | null;
  reason: 'ROUTINE' | 'COMPLAINT' | 'RETEST';
  complaintNo: string | null;
  retestOf: string | null;
  takenAt: string;
  takenBy: string;
  note: string | null;
  status: SampleStatus;
  lab: string | null;
  results: { code: string; name: string; nameTe: string; value: number; unit: string; limitText: string; ok: boolean }[];
  failed: string[];
  reportRef: string | null;
  resultBy: string | null;
  resultAt: string | null;
  incidentNo: string | null;
}

export type TripService = 'TANKER' | 'DESLUDGING' | 'JETTING';
export type TripStatus = 'TO_PAY' | 'BOOKED' | 'SENT' | 'ON_WAY' | 'COLLECTED' | 'DONE' | 'CANCELLED';

export interface TripSlots {
  service: TripService;
  vehicles: boolean;
  days: { date: string; slots: { code: string; from: string; to: string; left: number }[] }[];
  rebookDays: number;
  freeBecause: string | null;
  payWithinMinutes: number;
  categories: { code: string; nameEn: string; nameTe: string }[];
  sizes: { code: string; en: string; te: string; kl: number | null; charges: Record<string, string> }[];
}

export interface WaterTrip {
  bookingNo: string;
  service: TripService;
  serviceEn: string;
  serviceTe: string;
  channel: string;
  consumerNo: string | null;
  complaintNo: string | null;
  name: string;
  mobile: string;
  address: string;
  wardId: string;
  wardNumber: number | null;
  wardName: string | null;
  latitude: number | null;
  longitude: number | null;
  categoryCode: string;
  sizeCode: string;
  sizeKl: number | null;
  slotDate: string;
  slotCode: string;
  slotStartsAt: string;
  slotEndsAt: string;
  late: boolean;
  charge: string;
  freeBecause: string | null;
  incidentNo: string | null;
  status: TripStatus;
  orderId: string | null;
  receiptNo: string | null;
  refundWaiting: boolean;
  vehicle: { id?: string; regNo: string; latitude?: number | null; longitude?: number | null; seenAt?: string | null } | null;
  startedAt: string | null;
  doneAt: string | null;
  doneKl: number | null;
  photoRef: string | null;
  cancelReason: string | null;
  createdAt: string;
  manifest: {
    manifestNo: string; vehicleRegNo: string; operatorName: string | null; collectedKl: number; collectedAt: string; plantName: string | null; receivedKl: number | null;
    receivedAt: string | null; receivedBy: string | null; slipNo: string | null; note: string | null;
  } | null;
  driverUsername?: string | null;
  doneBy?: string | null;
  doneDistanceM?: number | null;
  createdBy?: string;
  track?: { latitude: number; longitude: number; at: string; source: string }[];
}

export interface WaterVehicle {
  id: string;
  regNo: string;
  service: TripService;
  serviceEn: string;
  capacityKl: number | null;
  operatorId: string | null;
  operatorName: string | null;
  licenceExpired: boolean;
  driverUsername: string | null;
  driverName: string | null;
  trackerId: string | null;
  isActive: boolean;
  latitude: number | null;
  longitude: number | null;
  seenAt: string | null;
  onTrip: string | null;
}

export interface WaterOperator { id: string; name: string; licenceNo: string; licenceUntil: string; expired: boolean; mobile: string | null; isActive: boolean; vehicles: number }

export interface SepticTank {
  id: string;
  consumerNo: string | null;
  upin: string | null;
  name: string;
  mobile: string;
  address: string;
  wardId: string;
  wardNumber: number | null;
  wardName: string | null;
  latitude: number | null;
  longitude: number | null;
  categoryCode: string;
  sizeKl: number | null;
  everyMonths: number;
  lastEmptiedOn: string | null;
  nextDueOn: string;
  due: boolean;
  overdue: boolean;
  bookingNo: string | null;
  isActive: boolean;
}

/** Money as text, so no paisa is lost on the way. */
export interface DcbLine { opening: string; demand: string; collection: string; adjustments: string; closing: string }

/** Water's performance over a period (SRS WTR-FR-031). */
export interface WaterPerformance {
  from: string;
  to: string;
  dcb: { rows: (DcbLine & { code: string; name: string })[]; total: DcbLine; efficiencyPercent: number | null };
  metering: { connections: number; metered: number; percent: number | null; byDma: { dma: AreaBrief | null; connections: number; metered: number; percent: number | null }[] };
  losses: { month: string | null; rows: WaterBalance[]; alertPercent: number };
  connectionSla: { done: number; within: number; withinPercent: number | null; averageDays: number | null; waiting: number; late: number };
  callSla: {
    rows: { callCode: string; nameEn: string; nameTe: string | null; allowedHours: number | null; calls: number; closed: number; within: number; late: number; withinPercent: number | null; averageHours: number | null }[];
    calls: number; within: number; late: number; withinPercent: number | null;
  };
  efficiencyByWard: { wardNumber: number | null; wardName: string | null; demand: string; collection: string; percent: number | null }[];
  defaulters: { consumerNo: string; consumerName: string; wardNumber: number | null; wardName: string | null; totalDue: number; oldestAgeDays: number }[];
  defaulterCount: number;
}
