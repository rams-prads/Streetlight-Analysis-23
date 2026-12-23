/** Module 6 (UCH) User Charges: what its API answers with. Money comes as text ("120.00"), as every amount is a decimal. */

export type UchMoney = string | number;

export interface UchWard { id: string; number: number; name: string }
/** One choice of a list the city keeps in its settings. */
export interface UchChoice { code: string; name: string; nameTe?: string }
export interface UchCategoryChoice extends UchChoice { grp: 'HOME' | 'SHOP' | 'STAY' | 'INSTITUTION' | 'INDUSTRY' | 'VENDOR' }
export interface UchConcessionKind extends UchChoice { percent: number; maxMonths: number; proof: string; groups: string[] }
export interface UchOffence extends UchChoice { amounts: number[] }
export interface UchPickupKind extends UchChoice { unit: string; unitTe?: string; base: number; perUnit: number }
export interface UchVehicle extends UchChoice { commercial?: boolean }
export interface UchParkingFine extends UchChoice { amount: number }
export interface UchEventKind extends UchChoice { route: boolean; nocs: string[]; yearly?: boolean; deposit: number }

/** Who is signed in, what they may do, and every list the forms choose from. */
export interface UchOptions {
  can: string[];
  username: string;
  wards: UchWard[];
  categories: UchCategoryChoice[];
  cycles: string[];
  collect: { door: string[]; counter: string[]; parking: string[] };
  concessionKinds: UchConcessionKind[];
  disputeKinds: UchChoice[];
  offences: UchOffence[];
  pickupKinds: UchPickupKind[];
  pickupLeadDays: number;
  spaceKinds: UchChoice[];
  purposes: UchChoice[];
  policeOver: number;
  bookLeadDays: number;
  bookAheadDays: number;
  vehicles: UchVehicle[];
  parkingZones: UchChoice[];
  parkingKinds: UchChoice[];
  parkingFines: UchParkingFine[];
  eventKinds: UchEventKind[];
  eventLeadDays: number;
  largeCrowd: number;
  committeeYears: number;
  roadConditions: string[];
  departments: UchChoice[] | Record<string, string>;
  spaces: { code: string; name: string }[];
}

export interface UchPage<T = any> { items: T[]; total: number; skip: number; limit: number; counts?: Record<string, number> }

/** What can be paid for at the counter. */
export interface UchCounterItem { refType: string; refNo: string; kindText: string; name: string; where: string | null; due: UchMoney; wardNumber: number | null; partAllowed: boolean }

export interface UchDue {
  refType: string; refNo: string; kindText: string; name: string; due: UchMoney; advance: UchMoney; buckets: Record<string, UchMoney>;
  parts: { component: string; amount: UchMoney }[]; partAllowed: boolean; payable: boolean;
}

export interface UchReceipt {
  receiptNo: string; refType: string; refNo: string; kindText: string; amount: UchMoney; paymentMode: string; channel: string; instrumentNo: string | null; payerName: string | null;
  allocation: Record<string, UchMoney>; status: string; statusReason: string | null; verificationCode: string; collectedBy: string | null; receiptDate: string; createdAt: string; message?: string;
}

export interface UchBay {
  code: string; name: string; nameTe: string; bays: number; inside: number; free: number; firstHour: UchMoney | null; nextHour: UchMoney | null; day: UchMoney | null;
  month: UchMoney | null; year: UchMoney | null; residentMonth: UchMoney | null; commercial: boolean;
}

export interface UchParkPlace {
  code: string; name: string; kind: string; kindText: string; kindTextTe?: string | null; zoneCode: string; zoneName: string; wardId: string; wardNumber: number; geometry: any; latitude: number; longitude: number;
  bays: UchBay[]; allBays: number; insideAll: number; opens: string; closes: string; residents: boolean; runBy: 'CITY' | 'CONTRACTOR'; isActive: boolean;
  roadNo?: string | null; contractor?: string | null; contractorMobile?: string | null; contractorUsername?: string | null; leaseNo?: string | null; leaseTo?: string | null;
  leaseMonth?: UchMoney | null; sharePercent?: UchMoney | null;
}

export interface UchTicket {
  ticketNo: string; placeCode: string; placeName: string; latitude: number; longitude: number; vehicleNo: string; vehicleClass: string; className: string; mobile: string | null; passNo: string | null;
  enteredAt: string; paidUntil: string | null; leftAt: string | null; working: string | null; charge: UchMoney; due: UchMoney | null; state: 'IN' | 'OUT'; overstayed: boolean; takenBy: string | null;
  moreToPay?: UchMoney; toLeave?: UchMoney; leaveWorking?: string; message?: string; receipt?: UchReceipt | null;
}

export interface UchSpace {
  code: string; name: string; kind: string; kindText: string; kindTextTe?: string | null; wardId: string; wardNumber: number; address: string; latitude: number | null; longitude: number | null; areaSqm: number | null; capacity: number;
  opens: string; closes: string; purposes: (UchChoice & { hour: UchMoney; day: UchMoney })[]; rates: Record<string, { hour: UchMoney; day: UchMoney }>; deposit: UchMoney; cleaning: UchMoney;
  groupMonth: UchMoney; conditions: string[]; isActive: boolean;
  taken?: { startsAt: string; endsAt: string; sharePercent: number; state: string; bookingNo?: string; title?: string }[];
  closed?: { fromDate: string; toDate: string; reason: string }[];
  aheadDays?: number; leadDays?: number; policeOver?: number; decideDays?: number; payHours?: number; cancel?: { daysBefore: number; refundPercent: number }[];
}
