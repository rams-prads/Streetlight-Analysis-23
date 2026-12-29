/**
 * The Water & Utility Billing sidebar, laid out like the Property Tax one: every screen a member of staff can open, grouped
 * by the kind of work, each shown only to the roles who do that work (by the permission that does it, WB-NF-10). A screen with
 * parts (for example Collection) lists each part as its own item, so the sidebar is the only navigation. A label is either a
 * key of the Water Telugu / English dictionary or plain English where the dictionary has no entry yet.
 */
export interface WaterNavItem {
  section: string;
  view?: string;
  icon: string;
  /** Key of the Water dictionary; when set it is the label in both languages. */
  labelKey?: string;
  /** English label, used when there is no dictionary key. */
  en: string;
  /** One line under the page title. */
  hint: string;
  anyOf: string[];
  /** Hidden from anyone holding one of these permissions (staff have their own way in). */
  hideWith?: string[];
  /** A page outside Water (the City Map), opened instead of a Water section. */
  route?: string;
}

export interface WaterNavGroup {
  key: string;
  en: string;
  te: string;
  items: WaterNavItem[];
}

export const WATER_HOME: WaterNavItem = {
  section: 'overview', icon: 'ri-home-5-line', labelKey: 'overview', en: 'Overview', anyOf: ['connection.view'],
  hint: 'The work waiting for you, and how collection stands',
};

export const WATER_NAV: WaterNavGroup[] = [
  {
    key: 'work', en: 'Work', te: 'పని',
    items: [
      { section: 'applications', icon: 'ri-file-list-3-line', labelKey: 'applications', en: 'Applications', anyOf: ['application.view'],
        hint: 'New connections, changes, reconnections and closures, step by step' },
      { section: 'approvals', icon: 'ri-checkbox-circle-line', labelKey: 'approvals', en: 'Approvals', anyOf: ['approval.decide', 'approval.request', 'tariff.approve'],
        hint: 'Waivers, adjustments and tariff changes that need a second person' },
      { section: 'complaints', view: 'complaints', icon: 'ri-feedback-line', labelKey: 'complaints', en: 'Complaints', anyOf: ['complaint.work', 'reports.view'],
        hint: 'Leaks, no supply and billing complaints, each with a time limit' },
      { section: 'incidents', icon: 'ri-broadcast-line', labelKey: 'areaIncidents', en: 'Area incidents', anyOf: ['incident.view'],
        hint: 'One problem behind many calls: raise it once, and everyone in the area is told' },
      { section: 'crews', icon: 'ri-team-line', labelKey: 'crews', en: 'Crews', anyOf: ['complaint.work'],
        hint: 'Who goes out: what each crew can do, its wards and hours, and its open jobs' },
      { section: 'call-types', icon: 'ri-timer-flash-line', labelKey: 'callTypes', en: 'Calls for service', anyOf: ['complaint.work'],
        hint: 'Every kind of call, how urgent it is, and by when it is reached and fixed' },
      { section: 'complaints', view: 'illegal', icon: 'ri-error-warning-line', labelKey: 'illegalConnections', en: 'Illegal connections', anyOf: ['complaint.work', 'reports.view'],
        hint: 'Suspected illegal connections, from inspection to decision' },
      { section: 'service', view: 'road-cuts', icon: 'ri-road-map-line', en: 'Road cuts', anyOf: ['roadcut.decide', 'roadcut.work'],
        hint: 'Permission to open a road, its repair, and the check that it is sound again' },
      { section: 'service', view: 'holders', icon: 'ri-user-shared-line', en: 'New holders', anyOf: ['connection.edit'],
        hint: 'When a property changes hands in Property Tax, its water connection follows' },
    ],
  },
  {
    key: 'field', en: 'Field', te: 'క్షేత్రం',
    items: [
      { section: 'readings', icon: 'ri-dashboard-3-line', labelKey: 'readings', en: 'Meters & readings', anyOf: ['reading.capture', 'reading.review'],
        hint: 'Routes, meter readings, the review queue and the meter register' },
      { section: 'field', icon: 'ri-walk-line', labelKey: 'field', en: 'Field app', anyOf: ['reading.capture', 'field.execute'],
        hint: 'Download your route, then read meters or log leaks, even with no signal' },
      { section: 'door-bill', icon: 'ri-bill-line', en: 'Bill at the door', anyOf: ['spot.bill'], hideWith: ['tariff.approve'],
        hint: 'Read the meter, give the bill and take the payment in one visit' },
      { section: 'service', view: 'special', icon: 'ri-calendar-check-line', en: 'Special readings', anyOf: ['reading.capture', 'connection.edit'],
        hint: 'Readings people asked for outside the usual round' },
      { section: 'trips', view: 'mine', icon: 'ri-steering-2-line', en: 'My trips', anyOf: ['trip.drive'], hideWith: ['trip.dispatch'], hint: 'The trips given to you: start, show the way, and add the proof' },
    ],
  },
  {
    key: 'network', en: 'Network', te: 'నెట్‌వర్క్',
    items: [
      { section: 'network', view: 'map', icon: 'ri-road-map-line', en: 'Network map', anyOf: ['network.view'], hint: 'Pressure zones, DMAs, pipes, valves and open leaks on one map' },
      { section: 'network', view: 'areas', icon: 'ri-shape-line', en: 'Zones and DMAs', anyOf: ['network.view'], hint: 'Where each part of the city gets its water from' },
      { section: 'network', view: 'assets', icon: 'ri-node-tree', en: 'Pipes and equipment', anyOf: ['network.view'], hint: 'Pipes, valves, bulk meters, hydrants, reservoirs and treatment plants' },
      { section: 'supply', view: 'times', icon: 'ri-time-line', en: 'Supply times', anyOf: ['network.view'], hint: 'When each area gets water; people are told when it changes' },
      { section: 'supply', view: 'shutdowns', icon: 'ri-pause-circle-line', en: 'Planned shutdowns', anyOf: ['network.view'], hint: 'Say when the water will be off, and everyone affected is told' },
    ],
  },
  {
    key: 'sewer', en: 'Sewerage', te: 'మురుగునీటి వ్యవస్థ',
    items: [
      { section: 'service', view: 'sewer', icon: 'ri-drop-line', en: 'Sewer connections', anyOf: ['sewer.manage', 'reports.view'], hint: 'Which houses are joined to the sewer, and which are late' },
      { section: 'service', view: 'sewer-areas', icon: 'ri-node-tree', en: 'Sewer areas', anyOf: ['sewer.manage', 'reports.view'], hint: 'Where a sewer is ready, by when houses must join, and how many have' },
    ],
  },
  {
    key: 'losses', en: 'Water losses', te: 'నీటి నష్టాలు',
    items: [
      { section: 'losses', view: 'balance', icon: 'ri-scales-3-line', en: 'Water balance', anyOf: ['losses.view'], hint: 'Water put in against water accounted for, by zone and DMA, each month' },
      { section: 'losses', view: 'faults', icon: 'ri-search-eye-line', en: 'Leaks and illegal use', anyOf: ['losses.view'], hint: 'Leaks, bursts and illegal connections, until each is repaired or decided' },
      { section: 'losses', view: 'drives', icon: 'ri-route-line', en: 'Leak searches', anyOf: ['losses.view'], hint: 'Searches of the DMAs that lose the most, and what they found' },
      { section: 'losses', view: 'inflows', icon: 'ri-dashboard-3-line', en: 'Bulk meters', anyOf: ['losses.view'], hint: 'What each bulk meter showed, day by day' },
      { section: 'losses', view: 'unbilled', icon: 'ri-drop-line', en: 'Allowed, not billed', anyOf: ['losses.view'], hint: 'Water given out without a bill: fire fighting, flushing, free tankers' },
    ],
  },
  {
    key: 'quality', en: 'Water quality', te: 'నీటి నాణ్యత',
    items: [
      { section: 'quality', view: 'points', icon: 'ri-test-tube-line', en: 'Sampling points', anyOf: ['quality.view'], hint: 'Where the water is tested, and which points are due' },
      { section: 'quality', view: 'samples', icon: 'ri-file-list-3-line', en: 'Samples and results', anyOf: ['quality.view'], hint: 'Every sample. When one fails, the area is told at once' },
    ],
  },
  {
    key: 'trips', en: 'Tankers and septic tanks', te: 'ట్యాంకర్లు, సెప్టిక్ ట్యాంకులు',
    items: [
      { section: 'trips', view: 'bookings', icon: 'ri-truck-line', en: 'Bookings', anyOf: ['trip.view'], hint: 'Tankers, septic tank emptying and sewer cleaning, from booking to proof' },
      { section: 'trips', view: 'tanks', icon: 'ri-recycle-line', en: 'Septic tanks', anyOf: ['trip.view'], hint: 'Tanks on the emptying cycle, and those that are due' },
      { section: 'trips', view: 'fleet', icon: 'ri-steering-2-line', en: 'Vehicles and operators', anyOf: ['trip.dispatch'], hint: 'The vehicles, their drivers and the licensed operators' },
    ],
  },
  {
    key: 'records', en: 'Records', te: 'రికార్డులు',
    items: [
      { section: 'connections', icon: 'ri-drop-line', labelKey: 'connections', en: 'Connections', anyOf: ['connection.view'],
        hint: 'Find any connection by number, name, mobile, address or UPIN' },
      { section: 'apartments', icon: 'ri-building-2-line', en: 'Apartment buildings', anyOf: ['bulk.read'],
        hint: 'Buildings on one bulk connection, the homes in each, and how the bill is shared' },
      { section: 'trades', icon: 'ri-store-2-line', en: 'Trades on home connections', anyOf: ['connection.view'],
        hint: 'Licensed trades in buildings whose water is still billed as a home' },
      { section: 'service', view: 'temporary', icon: 'ri-time-line', en: 'Temporary connections', anyOf: ['connection.edit', 'reports.view'],
        hint: 'Building work and events: when each ends, more time, and closing with the refund' },
      { section: 'map', icon: 'ri-map-2-line', labelKey: 'map', en: 'GIS map', anyOf: ['connection.view'], hint: 'Connections and collection on the city map' },
    ],
  },
  {
    key: 'billing', en: 'Billing', te: 'బిల్లింగ్',
    items: [
      { section: 'billing', view: 'bills', icon: 'ri-bill-line', labelKey: 'bills', en: 'Bills', anyOf: ['billing.view'], hint: 'Every bill raised, and its delivery' },
      { section: 'billing', view: 'run', icon: 'ri-play-list-add-line', labelKey: 'runBilling', en: 'Bill runs', anyOf: ['billing.run'],
        hint: 'Raise the bills for a cycle, route by route' },
      { section: 'billing', view: 'tariffs', icon: 'ri-percent-line', labelKey: 'tariffs', en: 'Tariffs', anyOf: ['billing.view'],
        hint: 'Water rates by category and slab, with their approvals' },
    ],
  },
  {
    key: 'collection', en: 'Collection', te: 'వసూలు',
    items: [
      { section: 'collection', view: 'counter', icon: 'ri-hand-coin-line', en: 'Take a payment', anyOf: ['payment.collect'],
        hint: 'Cash, cheque, demand draft or UPI, with a printed receipt' },
      { section: 'collection', view: 'receipts', icon: 'ri-file-paper-2-line', labelKey: 'receipts', en: 'Receipts', anyOf: ['payment.collect', 'payment.reconcile'],
        hint: 'Every receipt, with reprints and cancellations' },
      { section: 'collection', view: 'online', icon: 'ri-smartphone-line', en: 'Online payment', anyOf: ['payment.collect', 'payment.reconcile'],
        hint: 'Pay a bill through the payment gateway (stand-in gateway in this release)' },
      { section: 'collection', view: 'dayclose', icon: 'ri-calendar-check-line', en: 'Day-end closing', anyOf: ['dayclose.submit', 'dayclose.verify'],
        hint: 'Count the cash at the end of the day and hand it over' },
      { section: 'collection', view: 'reconcile', icon: 'ri-arrow-left-right-line', en: 'Reconciliation', anyOf: ['payment.reconcile'],
        hint: 'Match gateway and bank payments with the bank statement' },
    ],
  },
  {
    key: 'arrears', en: 'Arrears', te: 'బకాయిలు',
    items: [
      { section: 'arrears', view: 'ageing', icon: 'ri-user-unfollow-line', en: 'Defaulters', anyOf: ['arrears.manage', 'reports.view'],
        hint: 'Who owes what, and for how long' },
      { section: 'arrears', view: 'orders', icon: 'ri-mail-send-line', en: 'Notices and disconnection', anyOf: ['arrears.manage', 'field.execute'],
        hint: 'Notices, disconnection and reconnection orders, and their field proof' },
      { section: 'service', view: 'hearings', icon: 'ri-scales-3-line', en: 'Notices and hearings', anyOf: ['hearing.report', 'hearing.manage', 'hearing.decide'],
        hint: 'Tampered meters and answers to disconnection notices, heard before anything is decided' },
      { section: 'service', view: 'settlement', icon: 'ri-hand-coin-line', en: 'Settlement schemes', anyOf: ['settlement.propose', 'tariff.approve'],
        hint: 'Waive part of the late penalty for those who clear their dues in time' },
    ],
  },
  {
    key: 'reports', en: 'Reports', te: 'నివేదికలు',
    items: [
      { section: 'performance', icon: 'ri-speed-up-line', en: 'Performance', anyOf: ['reports.view'], hint: 'Dues, metering, water lost, and whether promised times are kept' },
      { section: 'reports', view: 'dcb', icon: 'ri-table-line', en: 'Demand, collection, balance', anyOf: ['reports.view'], hint: 'Opening balance, demand, collection and closing balance for any period' },
      { section: 'reports', view: 'billing', icon: 'ri-bill-line', en: 'Billing', anyOf: ['reports.view'], hint: 'Bills raised in a cycle' },
      { section: 'reports', view: 'reading', icon: 'ri-dashboard-3-line', en: 'Reading completion', anyOf: ['reports.view'], hint: 'How many meters have been read, by reader and route' },
      { section: 'reports', view: 'meter', icon: 'ri-tools-line', en: 'Meter status', anyOf: ['reports.view'], hint: 'Faulty meters and metered connections without a working meter' },
      { section: 'reports', view: 'disconnections', icon: 'ri-plug-line', en: 'Disconnections', anyOf: ['reports.view'], hint: 'Disconnections and reconnections in a period' },
      { section: 'reports', view: 'complaints', icon: 'ri-timer-line', en: 'Complaint time limits', anyOf: ['reports.view'], hint: 'Complaints resolved in time and past the limit' },
      { section: 'reports', view: 'heads', icon: 'ri-book-2-line', en: 'Account heads', anyOf: ['reports.view'], hint: 'Collection split by account head, for Finance' },
      { section: 'reports', view: 'analysis', icon: 'ri-line-chart-line', en: 'Consumption analysis', anyOf: ['reports.view'], hint: 'Zero, sudden-change and unusual consumption' },
      { section: 'reports', view: 'register', icon: 'ri-download-2-line', en: 'Register export', anyOf: ['reports.view'], hint: 'Export the connection register, and schedule report emails' },
    ],
  },
  {
    key: 'admin', en: 'Administration', te: 'పరిపాలన',
    items: [
      { section: 'admin', view: 'settings', icon: 'ri-equalizer-line', en: 'Rates & settings', anyOf: ['settings.manage', 'audit.view'], hint: 'Every rule the city may change, with its history' },
      { section: 'admin', view: 'categories', icon: 'ri-list-check-2', en: 'Categories', anyOf: ['settings.manage', 'audit.view'], hint: 'Consumer categories, in English and Telugu' },
      { section: 'admin', view: 'links', icon: 'ri-plug-line', en: 'Integration links', anyOf: ['settings.manage', 'audit.view'], hint: 'Planned links to other modules and systems' },
      { section: 'admin', view: 'audit', icon: 'ri-shield-check-line', en: 'Audit trail', anyOf: ['audit.view'], hint: 'Who changed what, and when' },
      { section: 'admin', view: 'events', icon: 'ri-inbox-2-line', en: 'Event outbox', anyOf: ['audit.view'], hint: 'Events raised for other systems' },
      { section: 'admin', view: 'api', icon: 'ri-code-s-slash-line', en: 'API call log', anyOf: ['audit.view'], hint: 'Calls made to the Water interface by other systems' },
      { section: 'admin', view: 'notifications', icon: 'ri-message-2-line', en: 'SMS / WhatsApp log', anyOf: ['audit.view'], hint: 'Every message sent to consumers' },
      { section: 'admin', view: 'migration', icon: 'ri-upload-cloud-2-line', en: 'Data migration', anyOf: ['migration.run'], hint: 'Load consumers from the old system' },
    ],
  },
  {
    key: 'services', en: 'Citizen services', te: 'పౌర సేవలు',
    items: [
      { section: 'citizen', view: 'connection', icon: 'ri-drop-line', en: 'My connection', anyOf: ['payment.online'],
        hint: 'The water connection on your property, found through your Property Tax account, or any connection by its consumer number' },
      { section: 'citizen', view: 'pay', icon: 'ri-hand-coin-line', en: 'Pay my bill', anyOf: ['payment.online'],
        hint: 'Pay all or part of what you owe, by UPI, card or net banking' },
      { section: 'citizen', view: 'bills', icon: 'ri-bill-line', en: 'Bills and receipts', anyOf: ['payment.online'],
        hint: 'Your bills, as printed, and the receipts for what you have paid' },
      { section: 'citizen', view: 'reading', icon: 'ri-dashboard-3-line', en: 'Send meter reading', anyOf: ['reading.self'],
        hint: 'Send the reading shown on your meter, with a photo' },
      { section: 'citizen', view: 'map', route: '/gis', icon: 'ri-map-2-line', en: 'See on the City Map', anyOf: ['payment.online'], hideWith: ['connection.view'],
        hint: 'Your properties and water connections on the city map' },
      { section: 'citizen', view: 'supply', icon: 'ri-time-line', en: 'Supply times', anyOf: ['payment.online'],
        hint: 'When water comes, planned shutdowns, and the last test of the water' },
      { section: 'citizen', view: 'vehicles', icon: 'ri-truck-line', en: 'Tanker or septic tank', anyOf: ['trip.book'], hideWith: ['trip.view'],
        hint: 'Book a water tanker, the emptying of a septic tank or the cleaning of a sewer' },
      { section: 'citizen', view: 'complaints', icon: 'ri-feedback-line', en: 'My complaints', anyOf: ['complaint.create'],
        hint: 'Report a leak, no supply or a billing problem, and follow it up' },
      { section: 'citizen', view: 'apply', icon: 'ri-file-add-line', en: 'Apply for a connection', anyOf: ['application.create'], hideWith: ['application.view'],
        hint: 'Apply for a new water connection and get an application number' },
    ],
  },
];

export const WATER_ROLE_LABEL: { [role: string]: { en: string; te: string } } = {
  super_admin: { en: 'Platform administrator', te: 'ప్లాట్‌ఫారమ్ నిర్వాహకులు' },
  system_admin: { en: 'Administrator', te: 'నిర్వాహకులు' },
  commissioner: { en: 'Commissioner', te: 'కమిషనర్' },
  water_officer: { en: 'Water section officer', te: 'నీటి విభాగ అధికారి' },
  revenue_officer: { en: 'Revenue officer', te: 'రెవెన్యూ అధికారి' },
  meter_reader: { en: 'Meter reader', te: 'మీటర్ రీడర్' },
  water_field_staff: { en: 'Water field staff', te: 'నీటి క్షేత్ర సిబ్బంది' },
  cashier: { en: 'Cashier', te: 'క్యాషియర్' },
  csc_operator: { en: 'Meeseva / CSC operator', te: 'మీసేవ / CSC ఆపరేటర్' },
  citizen: { en: 'Citizen', te: 'పౌరులు' },
};

const ROLE_ORDER = [
  'super_admin', 'system_admin', 'commissioner', 'water_officer', 'revenue_officer', 'water_field_staff', 'meter_reader', 'cashier', 'csc_operator', 'citizen',
];

/** The most senior role decides the label shown under the greeting. */
export function waterMainRole(roles: string[]): string {
  return ROLE_ORDER.find((r) => roles.includes(r)) || roles[0] || '';
}

export function waterAllowed(item: WaterNavItem, permissions: Set<string>): boolean {
  if (item.hideWith?.some((p) => permissions.has(p))) return false;
  return item.anyOf.length === 0 || item.anyOf.some((p) => permissions.has(p));
}

export function waterNavKey(item: WaterNavItem): string {
  return item.view ? `${item.section}/${item.view}` : item.section;
}
