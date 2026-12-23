/** Sewerage, apartments, temporary connections, road cuts, hearings, settlements and readings on request (SRS WTR-FR-003 to 021). */

export interface SewerScheme {
  id: string; schemeNo: string; name: string; places: string[]; commissionedOn: string; connectBy: string; chargeFrom: string; note: string | null; joined: number; notJoined: number; createdBy: string;
}

export interface SewerService {
  state: 'CONNECTED' | 'NOT_CONNECTED'; kind: 'WITH_WATER' | 'SEWER_ONLY'; chargeFrom: string | null; connectedOn: string | null; sewerLineNo: string | null; plotAreaSqm: number | null;
  developmentCharge: number | null; connectBy: string | null; scheme: string | null; late: boolean; consumerNo: string; consumerName: string; address: string; wardNumber: number | null; categoryCode: string;
}

export interface BulkSummary { consumerNo: string; association: string | null; address: string; status: string; billTo: 'ASSOCIATION' | 'UNITS'; splitBy: 'AREA' | 'METER' | 'EQUAL'; units: number; due: number }

export interface BulkUnit {
  consumerNo: string; label: string; holderName: string; mobileMasked: string | null; upin: string | null; areaSqft: number | null; areaPercent: number | null; subMeterNo: string | null;
  lastReading: number | null; reading: number | null; consumptionKl: number | null; due: number;
}

export interface BulkDetail extends Omit<BulkSummary, 'units'> {
  consumerName: string; contactName: string | null; contactMobile: string | null; cycle: string; cycleBillNo: string | null; units: BulkUnit[]; toRead: number; withoutArea: number;
}

export interface HolderChange {
  id: string; consumerNo: string; address: string; sourceNo: string; upin: string; oldName: string; newName: string; newMobileMasked: string | null; state: 'WAITING' | 'DONE' | 'REFUSED'; fee: number;
  note: string | null; decidedBy: string | null; decidedAt: string | null; createdAt: string;
}

export interface TemporaryConnection {
  purpose: string; purposeEn: string; purposeTe: string; permitNo: string; validFrom: string; validTo: string; state: 'ACTIVE' | 'EXPIRED' | 'ENDED'; stateText: string; daysLeft: number; extensions: number;
  endedAt: string | null; finalBillNo: string | null; consumerNo: string; consumerName: string; address: string; isMetered: boolean; wardNumber: number | null; due: number; deposit: number;
}

export type RoadCutState = 'ASKED' | 'GRANTED' | 'REFUSED' | 'CANCELLED' | 'CUT' | 'REPAIRED' | 'PASSED';
export interface RoadCut {
  cutNo: string; applicationNo: string | null; place: string; wardNumber: number | null; surface: string; surfaceEn: string; surfaceTe: string; lengthM: number; charge: number; latitude: number | null; longitude: number | null;
  state: RoadCutState; stateText: string; permissionNo: string | null; validUntil: string | null; decisionNote: string | null; cutOn: string | null; repairDueOn: string | null; late: boolean; repairedOn: string | null;
  repairedBy: string | null; repairPhoto: string | null; checkNote: string | null; createdAt: string;
}

export type HearingAction = 'issue' | 'reply' | 'schedule' | 'held' | 'cancel' | 'decide';
export interface WaterHearing {
  caseNo: string; purpose: 'TAMPER' | 'DISCONNECTION'; consumerNo: string; consumerName: string; address: string; wardNumber: number | null; refNo: string | null; grounds: string; photoRef: string | null;
  latitude: number | null; longitude: number | null; penalty: number; assessedKl: number | null; assessedCharge: number; state: string; stateText: string; issuedAt: string | null; replyBy: string | null;
  replyText: string | null; replyDocuments: string[]; repliedAt: string | null; hearingAt: string | null; hearingPlace: string | null; attended: boolean | null; hearingNote: string | null; outcome: string | null;
  outcomeText: string | null; orderText: string | null; finalPenalty: number | null; finalCharge: number | null; timeUntil: string | null; decidedAt: string | null; createdAt: string; actions?: HearingAction[];
  createdBy?: string; issuedBy?: string | null; decidedBy?: string | null; canReply?: boolean;
}

export interface SettlementScheme {
  schemeNo: string; name: string; fromDate: string; toDate: string; waivePercent: number; categories: string[]; orderRef: string; state: string; stateText: string; running: boolean; settled: number; waived: number;
  paid: number; createdBy: string;
}
export interface SettlementOffer { schemeNo: string; name: string; until: string; orderRef: string; due: number; waive: number; pay: number }

export interface SpecialReading {
  requestNo: string; consumerNo: string; consumerName: string; address: string; wardNumber: number | null; reason: string; wantedOn: string; fee: number; state: 'ASKED' | 'DONE' | 'CANCELLED'; stateText: string;
  doneBy: string | null; doneAt: string | null; createdAt: string;
}

/** Everything about a connection beyond its water: its sewer, its building, its relatives, its end date and its concession. */
export interface ConnectionService {
  sewer: SewerService | null;
  sewerAvailable: boolean;
  building: { association: string | null; billTo: string; splitBy: string; units: number } | null;
  relatedTo: { kind: string; kindText: string; consumerNo: string; consumerName: string; label: string | null; areaSqft: number | null; segmentNo: string | null } | null;
  related: { kind: string; kindText: string; consumerNo: string; categoryCode: string; label: string | null }[];
  temporary: TemporaryConnection | null;
  concession: { cardNo: string; fromDate: string; toDate: string | null } | null;
}

export interface CitizenServiceAnswer extends ConnectionService {
  notice: { orderNo: string; until: string; dues: number; answered: boolean } | null;
  cases: WaterHearing[];
  offer: SettlementOffer | null;
  combinedBill: boolean;
  specialReading: { fee: number; canAsk: boolean; wantedOn: string | null };
}
