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
  section: 'overview', icon: 'ri-home-5-line', en: 'Overview', te: 'అవలోకనం', anyOf: ['ticket.view', 'rti.view'],
  hint: 'The complaints and RTI applications waiting for you, and how the city is doing',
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
        hint: 'Fixed complaints to check by a call or a visit: a random sample each month, and every unhappy citizen' },
      { section: 'complaints', view: 'all', icon: 'ri-file-list-3-line', en: 'All complaints', te: 'అన్ని ఫిర్యాదులు', anyOf: ['ticket.view'],
        hint: 'Every complaint, open or closed, with search and filters' },
      { section: 'status', icon: 'ri-search-eye-line', en: 'Answer a query', te: 'స్థితి విచారణ', anyOf: ['status.find'],
        hint: 'What a person owes, or where their application or complaint stands, by its number' },
      { section: 'petitions', icon: 'ri-file-text-line', en: 'Petitions and hearings', te: 'అర్జీలు, విచారణలు', anyOf: ['petition.view'],
        hint: 'Written petitions, the grievance days people are heard on, and the reports on what was done' },
      { section: 'referrals', icon: 'ri-user-star-line', en: 'Sent by representatives', te: 'ప్రజాప్రతినిధులు పంపినవి', anyOf: ['referral.view'],
        hint: 'Complaints that came through councillors, MLAs and the MP, and the status letters that tell them how each is going' },
      { section: 'hotspots', icon: 'ri-map-pin-range-line', en: 'Hotspots', te: 'తరచూ సమస్య ఉన్న చోట్లు', anyOf: ['hotspot.view'],
        hint: 'Places and things the same complaint keeps coming from, and the work ordered to stop it for good' },
      { section: 'suggestions', icon: 'ri-lightbulb-line', en: 'Suggestions', te: 'సూచనలు', anyOf: ['suggestion.view'],
        hint: 'Ideas from citizens, each to be sent to the department it concerns and answered with a reason' },
      { section: 'surveys', icon: 'ri-survey-line', en: 'Ward surveys', te: 'వార్డు సర్వేలు', anyOf: ['survey.view', 'survey.ask'],
        hint: 'What people think of their ward: ask them, and read the score ward by ward' },
      { section: 'counter-ask', icon: 'ri-emotion-line', en: 'After a counter visit', te: 'కౌంటర్ సందర్శన తర్వాత', anyOf: ['feedback.counter'],
        hint: 'Ask people how their visit went as they leave: one question, three answers' },
      { section: 'extensions', icon: 'ri-time-line', en: 'More time asked', te: 'అదనపు సమయం', anyOf: ['extension.decide', 'extension.request'],
        hint: 'Requests for more time on a complaint; a second person decides' },
      { section: 'guarantee', icon: 'ri-government-line', en: 'Services guarantee', te: 'సేవల హామీ చట్టం', anyOf: ['guarantee.view'],
        hint: 'Complaints past the time limit in the state’s services guarantee law, and the penalties for them' },
      { section: 'log', icon: 'ri-add-circle-line', en: 'Log a complaint', te: 'ఫిర్యాదు నమోదు', anyOf: ['ticket.create'], hideWith: ['citizen.self'],
        hint: 'For a walk-in, a phone call, a letter or a message: the mobile is checked by a one-time code' },
    ],
  },
  {
    key: 'rti', en: 'Right to Information', te: 'సమాచార హక్కు',
    items: [
      { section: 'rti', view: 'mine', icon: 'ri-question-answer-line', en: 'Waiting for my reply', te: 'నా సమాధానం కోసం', anyOf: ['rti.reply'],
        hint: 'Applications you are the PIO for, the one due soonest first' },
      { section: 'rti', view: 'open', icon: 'ri-file-search-line', en: 'Open applications', te: 'తెరిచిన దరఖాస్తులు', anyOf: ['rti.view'],
        hint: 'Every RTI application not yet answered: waiting for a fee, with the PIO, or waiting for a fee for copies' },
      { section: 'rti', view: 'late', icon: 'ri-alarm-warning-line', en: 'Past the RTI time limit', te: 'RTI గడువు దాటినవి', anyOf: ['rti.view'],
        hint: 'No reply within the time limit: the law treats these as refused, and the applicant may appeal' },
      { section: 'rti-inputs', icon: 'ri-questionnaire-line', en: 'Asked of departments', te: 'విభాగాలను అడిగినవి', anyOf: ['rti.input'],
        hint: 'Information a Public Information Officer needs from a department to answer an RTI application' },
      { section: 'rti-appeals', icon: 'ri-scales-3-line', en: 'Appeals', te: 'అప్పీళ్లు', anyOf: ['rti.view'],
        hint: 'First appeals to the appellate authority, and second appeals with the Information Commission' },
      { section: 'rti-penalties', icon: 'ri-auction-line', en: 'Penalties', te: 'జరిమానాలు', anyOf: ['rti.view_all'],
        hint: 'Penalties the Information Commission put on officers, and whether each has been recovered' },
      { section: 'rti', view: 'all', icon: 'ri-file-list-3-line', en: 'All applications', te: 'అన్ని దరఖాస్తులు', anyOf: ['rti.view', 'rti.apply'], hideWith: ['citizen.self'],
        hint: 'Every RTI application, with search and filters' },
      { section: 'rti-take', icon: 'ri-file-add-line', en: 'Take an RTI application', te: 'RTI దరఖాస్తు స్వీకరణ', anyOf: ['rti.apply'], hideWith: ['citizen.self'],
        hint: 'At the counter, by post, by e-mail or from the state portal: the fee is taken here, or waived for people below the poverty line' },
      { section: 'rti-register', icon: 'ri-book-open-line', en: 'Section 4 disclosures', te: 'సెక్షన్ 4 ప్రకటనలు', anyOf: ['rti.disclosure_manage'],
        hint: 'What the corporation publishes without being asked; each item is reviewed at least once a year' },
    ],
  },
  {
    key: 'reports', en: 'Reports', te: 'నివేదికలు',
    items: [
      { section: 'happiness', icon: 'ri-emotion-happy-line', en: 'Happiness index', te: 'సంతోష సూచిక', anyOf: ['governance.view'],
        hint: 'One number for how people feel about the city: where it is best and worst, and what pulls it down' },
      { section: 'governance', icon: 'ri-government-line', en: 'Good governance', te: 'సుపరిపాలన', anyOf: ['governance.view'],
        hint: 'How quickly, how well and how openly the city deals with people, with league tables' },
      { section: 'committee', icon: 'ri-file-chart-line', en: 'Committee reports', te: 'కమిటీ నివేదికలు', anyOf: ['governance.view'],
        hint: 'The month’s good governance report for the Standing Committee, made each time a month ends' },
      { section: 'dashboard', icon: 'ri-bar-chart-box-line', en: 'Dashboard', te: 'డాష్‌బోర్డ్', anyOf: ['dashboard.view'],
        hint: 'Open and late complaints, how fast each department fixes them, where they come from and what citizens think' },
      { section: 'quality', icon: 'ri-medal-line', en: 'Quality scores', te: 'నాణ్యత స్కోర్లు', anyOf: ['dashboard.view'],
        hint: 'How each officer, ward and kind of complaint does when closed work is checked again at random' },
      { section: 'rti-returns', icon: 'ri-file-chart-line', en: 'RTI returns', te: 'RTI నివేదికలు', anyOf: ['rti.returns'],
        hint: 'Quarterly and annual returns for the Information Commission, worked out from the register, to print and mark as filed' },
      { section: 'rti-dashboard', icon: 'ri-pie-chart-2-line', en: 'RTI dashboard', te: 'RTI డాష్‌బోర్డ్', anyOf: ['rti.view'],
        hint: 'Applications received and answered in time, unit by unit, decisions, appeals and fees' },
    ],
  },
  {
    key: 'admin', en: 'Administration', te: 'పరిపాలన',
    items: [
      { section: 'admin', view: 'departments', icon: 'ri-organization-chart', en: 'Departments', te: 'విభాగాలు',
        anyOf: ['settings.manage'], hint: 'Who in each department gets its complaints, and who they move up to' },
      { section: 'kinds', icon: 'ri-node-tree', en: 'Kinds of complaint', te: 'ఫిర్యాదు రకాలు', anyOf: ['settings.manage'],
        hint: 'Sub-categories, time limits, who owns the work, and how each kind is proved' },
      { section: 'knowledge', icon: 'ri-book-read-line', en: 'Guides and answers', te: 'మార్గదర్శకాలు, సమాధానాలు', anyOf: ['knowledge.manage'],
        hint: 'What citizens read and the assistant answers from, and the questions it could not answer' },
      { section: 'assets', icon: 'ri-qr-code-line', en: 'QR codes', te: 'QR కోడ్‌లు', anyOf: ['asset.manage'],
        hint: 'Street lights, bins, toilets and other things people can scan to report a problem, and their labels to print' },
      { section: 'admin', view: 'rules', icon: 'ri-equalizer-line', en: 'Rules', te: 'నియమాలు', anyOf: ['settings.manage', 'log.view'],
        hint: 'Priority, repeats, reopening, automatic closing, quality checks and extra time' },
      { section: 'rti-units', icon: 'ri-user-star-line', en: 'RTI officers', te: 'RTI అధికారులు', anyOf: ['rti.units_manage'],
        hint: 'Each RTI unit’s Public Information Officer, assistant PIOs and first appellate authority' },
      { section: 'rti-rules', icon: 'ri-scales-line', en: 'RTI rules', te: 'RTI నియమాలు', anyOf: ['rti.units_manage'],
        hint: 'RTI fees, time limits, grounds for withholding, and the Information Commission' },
      { section: 'admin', view: 'messages', icon: 'ri-message-2-line', en: 'Message log', te: 'సందేశాల లాగ్', anyOf: ['log.view'],
        hint: 'Every SMS, WhatsApp and e-mail sent (stand-in sender in this release: nothing leaves the server)' },
    ],
  },
  {
    key: 'services', en: 'Citizen services', te: 'పౌర సేవలు',
    items: [
      { section: 'citizen', view: 'status', icon: 'ri-list-check-3', en: 'Where things stand', te: 'నా పనుల స్థితి', anyOf: ['citizen.self'],
        hint: 'Everything you have with the city: dues, licences, applications, complaints and RTI, as of now' },
      { section: 'citizen', view: 'help', icon: 'ri-question-answer-line', en: 'Help and answers', te: 'సహాయం, సమాధానాలు', anyOf: ['chat.ask'],
        hint: 'Ask a question, or read the guides and the papers each service needs' },
      { section: 'citizen', view: 'mine', icon: 'ri-feedback-line', en: 'My complaints', te: 'నా ఫిర్యాదులు', anyOf: ['citizen.self'],
        hint: 'Follow your complaints, say if it is fixed, or reopen one that is not fixed' },
      { section: 'citizen', view: 'report', icon: 'ri-add-circle-line', en: 'Report a problem', te: 'సమస్య తెలియజేయండి', anyOf: ['citizen.self'],
        hint: 'Tell the city about a problem near you; it goes straight to the team that fixes it' },
      { section: 'citizen', view: 'say', icon: 'ri-lightbulb-line', en: 'Have your say', te: 'మీ అభిప్రాయం', anyOf: ['survey.answer'],
        hint: 'Answer a survey about your ward, or suggest something to the city' },
      { section: 'citizen', view: 'rti', icon: 'ri-file-search-line', en: 'My RTI applications', te: 'నా RTI దరఖాస్తులు', anyOf: ['citizen.self'],
        hint: 'Follow your requests for information, pay fees, read replies and appeal' },
      { section: 'citizen', view: 'rti-apply', icon: 'ri-file-add-line', en: 'Apply for information', te: 'సమాచారం కోసం దరఖాస్తు', anyOf: ['citizen.self'],
        hint: 'Ask the corporation for information under the RTI Act' },
      { section: 'citizen', view: 'disclosures', icon: 'ri-book-open-line', en: 'What the city publishes', te: 'నగరం ప్రచురించేది', anyOf: ['citizen.self'],
        hint: 'Published under Section 4 of the RTI Act, without anyone having to ask' },
    ],
  },
];

/** Complaint lists the home page links to that are not in the sidebar: each still has its own title and hint. */
export const GRV_EXTRA_VIEWS: GrvNavItem[] = [
  { section: 'hotspots', view: 'late', icon: 'ri-map-pin-range-line', en: 'Preventive work past its date', te: 'గడువు దాటిన నివారణ పనులు', anyOf: ['hotspot.view'],
    hint: 'Work ordered to stop a repeated problem that is not finished by its date' },
  { section: 'knowledge', view: 'questions', icon: 'ri-questionnaire-line', en: 'Questions to answer', te: 'సమాధానం రాయాల్సిన ప్రశ్నలు', anyOf: ['knowledge.manage'],
    hint: 'What people asked the assistant and it could not answer, or whose answer did not help' },
  { section: 'knowledge', view: 'review', icon: 'ri-book-read-line', en: 'Guides to look over', te: 'సమీక్షించాల్సిన మార్గదర్శకాలు', anyOf: ['knowledge.manage'],
    hint: 'Guides and answers whose review date has come: check that each is still right, and save it' },
  { section: 'complaints', view: 'unassigned', icon: 'ri-user-unfollow-line', en: 'Not yet given to anyone', te: 'ఇంకా ఎవరికీ ఇవ్వనివి',
    anyOf: ['ticket.assign'], hint: 'Complaints no one has been given yet: no one is set for their ward' },
  { section: 'complaints', view: 'stuck', icon: 'ri-share-forward-line', en: 'To be sent on', te: 'పంపాల్సినవి', anyOf: ['ticket.assign'],
    hint: 'Another module does this work, but it needs a number first, or it was sent back as not theirs' },
  { section: 'complaints', view: 'repeats', icon: 'ri-file-copy-2-line', en: 'Possible repeats', te: 'పునరావృతాలు', anyOf: ['ticket.merge'],
    hint: 'Open complaints that look like another open one nearby; join them so the work is done once' },
  { section: 'complaints', view: 'reopened', icon: 'ri-restart-line', en: 'Reopened again and again', te: 'పదేపదే తెరిచినవి', anyOf: ['ticket.assign'],
    hint: 'Complaints the citizen or a quality check has sent back more than once; each goes to a higher level' },
  { section: 'complaints', view: 'vip', icon: 'ri-vip-crown-line', en: 'VIP references', te: 'VIP సూచనలు', anyOf: ['ticket.priority'],
    hint: 'Open complaints referred by a councillor, MLA or other VIP' },
  { section: 'complaints', view: 'rating', icon: 'ri-emotion-line', en: 'Waiting for the citizen', te: 'పౌరుడి సమాధానం కోసం', anyOf: ['ticket.view'],
    hint: 'Fixed complaints the citizen has not answered about yet; they close by themselves after a few days' },
  { section: 'petitions', view: 'hearings', icon: 'ri-calendar-event-line', en: 'Hearings to record', te: 'నమోదు చేయాల్సిన విచారణలు', anyOf: ['petition.view'],
    hint: 'Petitions with a turn at a grievance day whose hearing is not recorded yet' },
  { section: 'petitions', view: 'reports', icon: 'ri-draft-line', en: 'Action-taken reports to write', te: 'రాయాల్సిన చర్యల నివేదికలు', anyOf: ['petition.view'],
    hint: 'Petitions a senior officer wants a report on, the one due soonest first' },
  { section: 'petitions', view: 'review', icon: 'ri-file-check-line', en: 'Action-taken reports to review', te: 'సమీక్షించాల్సిన చర్యల నివేదికలు', anyOf: ['petition.view'],
    hint: 'Reports a senior officer accepts or sends back' },
  { section: 'referrals', view: 'due', icon: 'ri-mail-send-line', en: 'Status letters due', te: 'పంపాల్సిన స్థితి లేఖలు', anyOf: ['referral.manage'],
    hint: 'Representatives with open complaints who have not had a status letter for a while' },
  { section: 'rti', view: 'fee_due', icon: 'ri-money-rupee-circle-line', en: 'Waiting for a fee', te: 'రుసుము కోసం', anyOf: ['rti.view'],
    hint: 'RTI applications waiting for the application fee or the fee for copies' },
];

export const GRV_ROLE_LABEL: { [role: string]: { en: string; te: string } } = {
  super_admin: { en: 'Platform administrator', te: 'ప్లాట్‌ఫారమ్ నిర్వాహకులు' },
  system_admin: { en: 'Administrator', te: 'నిర్వాహకులు' },
  commissioner: { en: 'Commissioner', te: 'కమిషనర్' },
  additional_commissioner: { en: 'Additional Commissioner', te: 'అదనపు కమిషనర్' },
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
