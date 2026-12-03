/**
 * The Grievance sidebar, laid out like Property Tax's and Water's: every screen grouped by the kind of work, each shown only to
 * the people whose permissions do that work (the server sends them in /grv/me). Labels carry English and Telugu.
 */
export interface GrvNavItem {
  section: string;
  view?: string;
  icon: string;
  en: string;
  te: string;
  /** One line under the page title. */
  hint: string;
  anyOf: string[];
  /** Hidden from anyone holding one of these permissions (staff have their own way in). */
  hideWith?: string[];
}

export interface GrvNavGroup {
  key: string;
  en: string;
  te: string;
  items: GrvNavItem[];
}

export const GRV_HOME: GrvNavItem = {
  section: 'overview', icon: 'ri-home-5-line', en: 'Overview', te: 'అవలోకనం', anyOf: ['ticket.view'],
  hint: 'The complaints waiting for you, and how the city is doing',
};

export const GRV_NAV: GrvNavGroup[] = [
  {
    key: 'work', en: 'Work', te: 'పని',
    items: [
      { section: 'complaints', view: 'open', icon: 'ri-inbox-line', en: 'Open complaints', te: 'తెరిచిన ఫిర్యాదులు', anyOf: ['ticket.view'],
        hint: 'Every open complaint you can see, the one due soonest first' },
      { section: 'complaints', view: 'mine', icon: 'ri-user-received-2-line', en: 'Given to me', te: 'నాకు ఇచ్చినవి', anyOf: ['ticket.work'],
        hint: 'Complaints you are to fix, with their time limits' },
      { section: 'complaints', view: 'late', icon: 'ri-alarm-warning-line', en: 'Past the time limit', te: 'గడువు దాటినవి', anyOf: ['ticket.view'],
        hint: 'Open complaints whose time limit has passed; each is moved up to a senior officer' },
      { section: 'complaints', view: 'checks', icon: 'ri-shield-check-line', en: 'Quality checks', te: 'నాణ్యత తనిఖీలు', anyOf: ['audit.do'],
        hint: 'Fixed complaints to check: every low rating, and a sample of the rest' },
      { section: 'complaints', view: 'all', icon: 'ri-file-list-3-line', en: 'All complaints', te: 'అన్ని ఫిర్యాదులు', anyOf: ['ticket.view'],
        hint: 'Every complaint, open or closed, with search and filters' },
      { section: 'extensions', icon: 'ri-time-line', en: 'More time asked', te: 'అదనపు సమయం', anyOf: ['extension.decide', 'extension.request'],
        hint: 'Requests for more time on a complaint; a second person decides' },
      { section: 'log', icon: 'ri-add-circle-line', en: 'Log a complaint', te: 'ఫిర్యాదు నమోదు', anyOf: ['ticket.create'], hideWith: ['citizen.self'],
        hint: 'For a walk-in, a phone call, a letter or a message: the mobile is checked by a one-time code' },
    ],
  },
  {
    key: 'reports', en: 'Reports', te: 'నివేదికలు',
    items: [
      { section: 'dashboard', icon: 'ri-bar-chart-box-line', en: 'Dashboard', te: 'డాష్‌బోర్డ్', anyOf: ['dashboard.view'],
        hint: 'Open and late complaints, how fast each department fixes them, where they come from and what citizens think' },
    ],
  },
  {
    key: 'admin', en: 'Administration', te: 'పరిపాలన',
    items: [
      { section: 'admin', view: 'departments', icon: 'ri-organization-chart', en: 'Departments and time limits', te: 'విభాగాలు, గడువులు',
        anyOf: ['settings.manage'], hint: 'Who gets each kind of complaint, who it moves up to, and how long each may take' },
      { section: 'admin', view: 'rules', icon: 'ri-equalizer-line', en: 'Rules', te: 'నియమాలు', anyOf: ['settings.manage', 'log.view'],
        hint: 'Priority, repeats, reopening, automatic closing, quality checks and extra time' },
      { section: 'admin', view: 'messages', icon: 'ri-message-2-line', en: 'Message log', te: 'సందేశాల లాగ్', anyOf: ['log.view'],
        hint: 'Every SMS, WhatsApp and e-mail sent (stand-in sender in this release: nothing leaves the server)' },
    ],
  },
  {
    key: 'services', en: 'Citizen services', te: 'పౌర సేవలు',
    items: [
      { section: 'citizen', view: 'mine', icon: 'ri-feedback-line', en: 'My complaints', te: 'నా ఫిర్యాదులు', anyOf: ['citizen.self'],
        hint: 'Follow your complaints, rate the work, or reopen one that is not fixed' },
      { section: 'citizen', view: 'report', icon: 'ri-add-circle-line', en: 'Report a problem', te: 'సమస్య తెలియజేయండి', anyOf: ['citizen.self'],
        hint: 'Tell the city about a problem near you; it goes straight to the team that fixes it' },
    ],
  },
];

/** Complaint lists the home page links to that are not in the sidebar: each still has its own title and hint. */
export const GRV_EXTRA_VIEWS: GrvNavItem[] = [
  { section: 'complaints', view: 'unassigned', icon: 'ri-user-unfollow-line', en: 'Not yet given to anyone', te: 'ఇంకా ఎవరికీ ఇవ్వనివి',
    anyOf: ['ticket.assign'], hint: 'Complaints no one has been given yet: no one is set for their ward' },
  { section: 'complaints', view: 'repeats', icon: 'ri-file-copy-2-line', en: 'Possible repeats', te: 'పునరావృతాలు', anyOf: ['ticket.merge'],
    hint: 'Open complaints that look like another open one nearby; join them so the work is done once' },
  { section: 'complaints', view: 'vip', icon: 'ri-vip-crown-line', en: 'VIP references', te: 'VIP సూచనలు', anyOf: ['ticket.priority'],
    hint: 'Open complaints referred by a councillor, MLA or other VIP' },
  { section: 'complaints', view: 'rating', icon: 'ri-star-line', en: 'Waiting for a rating', te: 'రేటింగ్ కోసం', anyOf: ['ticket.view'],
    hint: 'Fixed complaints the citizen has not rated yet; they close by themselves after a few days' },
];

export const GRV_ROLE_LABEL: { [role: string]: { en: string; te: string } } = {
  super_admin: { en: 'Platform administrator', te: 'ప్లాట్‌ఫారమ్ నిర్వాహకులు' },
  system_admin: { en: 'Administrator', te: 'నిర్వాహకులు' },
  commissioner: { en: 'Commissioner', te: 'కమిషనర్' },
  grievance_officer: { en: 'Grievance cell officer', te: 'ఫిర్యాదుల విభాగ అధికారి' },
  water_officer: { en: 'Water section officer', te: 'నీటి విభాగ అధికారి' },
  revenue_officer: { en: 'Revenue officer', te: 'రెవెన్యూ అధికారి' },
  engineering_officer: { en: 'Engineering officer', te: 'ఇంజినీరింగ్ అధికారి' },
  health_officer: { en: 'Health officer', te: 'ఆరోగ్య అధికారి' },
  town_planner: { en: 'Town planner', te: 'టౌన్ ప్లానర్' },
  assistant_engineer: { en: 'Assistant engineer', te: 'సహాయ ఇంజినీర్' },
  sanitary_inspector: { en: 'Sanitary inspector', te: 'శానిటరీ ఇన్‌స్పెక్టర్' },
  revenue_inspector: { en: 'Revenue inspector', te: 'రెవెన్యూ ఇన్‌స్పెక్టర్' },
  water_field_staff: { en: 'Water field staff', te: 'నీటి క్షేత్ర సిబ్బంది' },
  call_centre_agent: { en: 'Call centre agent', te: 'కాల్ సెంటర్ ఏజెంట్' },
  csc_operator: { en: 'Meeseva / CSC operator', te: 'మీసేవ / CSC ఆపరేటర్' },
  citizen: { en: 'Citizen', te: 'పౌరులు' },
};

const ROLE_ORDER = Object.keys(GRV_ROLE_LABEL);

/** The most senior role decides the label shown under the greeting. */
export function grvMainRole(roles: string[]): string {
  return ROLE_ORDER.find((r) => roles.includes(r)) || roles[0] || '';
}

export function grvAllowed(item: GrvNavItem, permissions: Set<string>): boolean {
  if (item.hideWith?.some((p) => permissions.has(p))) return false;
  return item.anyOf.length === 0 || item.anyOf.some((p) => permissions.has(p));
}

export function grvNavKey(item: GrvNavItem): string {
  return item.view ? `${item.section}/${item.view}` : item.section;
}
