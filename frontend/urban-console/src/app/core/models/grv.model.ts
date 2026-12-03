/** Module 3 (GRV) - Citizen Service Desk & Grievance: the shapes the API returns (backend app/api/v1/grv). */

export type GrvStatus = 'OPEN' | 'ASSIGNED' | 'IN_PROGRESS' | 'REOPENED' | 'RESOLVED' | 'CLOSED' | 'REJECTED' | 'MERGED';
export type GrvPriority = 'NORMAL' | 'HIGH' | 'URGENT';

export interface GrvPerson {
  username: string;
  name: string;
  isOfficer?: boolean;
}

export interface GrvCategory {
  code: string;
  departmentCode: string;
  nameEn: string;
  nameTe: string | null;
  slaHours: number;
  defaultPriority: GrvPriority;
  keywords: string[];
  icon: string | null;
  isActive: boolean;
}

export interface GrvDepartment {
  code: string;
  nameEn: string;
  nameTe: string | null;
  isActive: boolean;
  categories: GrvCategory[];
  /** Staff only. */
  officer?: GrvPerson | null;
  field?: GrvPerson[];
  wardAssignees?: { [wardNumber: string]: GrvPerson | null };
  escalation?: GrvPerson[];
}

export interface GrvWard {
  wardId: string;
  wardNumber: number;
  wardName: string;
  zoneId: string | null;
  zoneName: string | null;
}

export interface GrvAccess {
  username: string;
  name: string;
  roles: string[];
  tenantId: string;
  permissions: string[];
  officerOf: string[];
  fieldOf: string[];
  cityWide: boolean;
  isCitizen: boolean;
  departments: GrvDepartment[];
  wards: GrvWard[];
  channels: string[];
  reopenDays: number;
  extension: { maxHours: number; maxCount: number };
}

export interface GrvTicket {
  id: string;
  ticketNo: string;
  channel: string;
  categoryCode: string;
  categoryEn: string;
  categoryTe: string | null;
  departmentCode: string;
  departmentEn: string;
  departmentTe: string | null;
  description: string;
  complainantName: string | null;
  mobileVerified: boolean;
  identityMethod: string;
  wardId: string | null;
  wardNumber: number | null;
  wardName: string | null;
  zoneName: string | null;
  address: string | null;
  landmark: string | null;
  latitude: number | null;
  longitude: number | null;
  photoRef: string | null;
  priority: GrvPriority;
  isVip: boolean;
  status: GrvStatus;
  assignedToName: string | null;
  slaHours: number;
  slaDueAt: string;
  late: boolean;
  hoursLeft: number | null;
  escalationLevel: number;
  extensionHours: number;
  resolutionRemark: string | null;
  resolutionPhotoRef: string | null;
  resolvedAt: string | null;
  resolvedWithinSla: boolean | null;
  closedAt: string | null;
  closeReason: string | null;
  reopenCount: number;
  rating: number | null;
  feedback: string | null;
  auditStatus: string | null;
  mergedInto: string | null;
  createdAt: string;
  canRate: boolean;
  canReopen: boolean;
  // staff only
  mobileMasked?: string | null;
  email?: string | null;
  vipReference?: string | null;
  wardSource?: string | null;
  assignedTo?: string | null;
  assignedAt?: string | null;
  escalatedTo?: string | null;
  escalatedToName?: string | null;
  resolvedBy?: string | null;
  resolvedByName?: string | null;
  auditRemark?: string | null;
  auditedBy?: string | null;
  possibleDuplicateOf?: string | null;
  autoClassified?: boolean;
  citizenUsername?: string | null;
  createdBy?: string | null;
  /** Only on the reply to a new complaint. */
  possibleDuplicates?: { ticketNo: string; status: string; distanceM: number | null; createdAt: string }[];
}

export interface GrvEvent {
  action: string;
  remark: string | null;
  fromStatus: string | null;
  toStatus: string | null;
  at: string;
  internal: boolean;
  actor: string | null;
  actorName: string | null;
}

export interface GrvExtension {
  id: string;
  ticketNo?: string;
  categoryCode?: string;
  departmentCode?: string;
  description?: string;
  slaDueAt?: string;
  hours: number;
  reason: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED';
  requestedBy: string;
  requestedByName?: string;
  requestedAt: string;
  decidedBy: string | null;
  decidedAt: string | null;
  decisionRemark: string | null;
}

/** What this person may do to the ticket now (the server decides; the screen only shows these). */
export interface GrvAbilities {
  assign: boolean;
  start: boolean;
  resolve: boolean;
  transfer: boolean;
  priority: boolean;
  reject: boolean;
  merge: boolean;
  note: boolean;
  requestExtension: boolean;
  decideExtension: boolean;
  audit: boolean;
  reopenAsStaff: boolean;
  rate: boolean;
  reopen: boolean;
}

export interface GrvTicketDetail extends GrvTicket {
  timeline: GrvEvent[];
  extensions?: GrvExtension[];
  joined?: { ticketNo: string; complainantName: string | null; createdAt: string }[];
  similar?: { ticketNo: string; status: string; distanceM: number | null; createdAt: string; description: string }[];
  team?: GrvPerson[];
  can: GrvAbilities;
}

export interface GrvSimilar {
  ticketNo: string;
  status: string;
  distanceM: number | null;
  createdAt: string;
  address: string | null;
  wardNumber: number | null;
  slaDueAt: string;
}

export interface GrvWorkCount {
  count: number;
  late: number;
}

export type GrvWork = { [key: string]: GrvWorkCount };

export interface GrvDashboard {
  days: number;
  scope: 'city' | 'department';
  figures: {
    open: number;
    late: number;
    received: number;
    resolved: number;
    withinLimitPct: number | null;
    avgRating: number | null;
    ratedCount: number;
    avgHoursToFix: number | null;
    reopened: number;
    vipOpen: number;
    escalated: number;
  };
  departments: {
    code: string; nameEn: string; nameTe: string | null; open: number; late: number; received: number; resolved: number;
    withinLimitPct: number | null; avgRating: number | null; avgHoursToFix: number | null;
  }[];
  wards: {
    wardId: string; wardNumber: number; wardName: string; zoneName: string | null; received: number; open: number; late: number;
    latitude: number | null; longitude: number | null;
  }[];
  categories: { code: string; nameEn: string; nameTe: string | null; departmentCode: string | null; received: number; open: number }[];
  channels: { channel: string; count: number }[];
  trend: { date: string; received: number; resolved: number }[];
  ratings: { stars: number; count: number }[];
}

export interface GrvSetting {
  key: string;
  value: any;
  description: string;
}

export interface GrvMessage {
  id: string;
  channel: string;
  recipient: string;
  template: string;
  ticketNo: string | null;
  messageEn: string;
  messageTe: string | null;
  status: string;
  createdAt: string;
}
