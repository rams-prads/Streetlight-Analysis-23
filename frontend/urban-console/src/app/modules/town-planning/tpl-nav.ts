/** The Town Planning sidebar: pages grouped by kind of work, each shown only to those who hold a permission for it. A citizen has the same sidebar with their own pages. */
export interface TplNavItem {
  section: string;
  icon: string;
  en: string;
  te: string;
  /** One line under the page title. */
  hint: string;
  hintTe?: string;
  /** Shown to anyone holding one of these. */
  permission: string | string[];
}

export interface TplNavGroup { key: string; en: string; te: string; items: TplNavItem[] }

export const TPL_CITIZEN_NAV: TplNavGroup[] = [
  {
    key: 'mine', en: 'My land and plans', te: 'నా భూమి, ప్రణాళికలు', items: [
      { section: 'mine', icon: 'ri-home-4-line', en: 'My applications', te: 'నా దరఖాస్తులు', hint: 'What you applied for and what is next', hintTe: 'మీ దరఖాస్తులు, తర్వాతి చర్య', permission: 'portal.use' },
      { section: 'check', icon: 'ri-map-pin-range-line', en: 'Check a plot', te: 'స్థలం పరిశీలించండి', hint: 'What may be built on a piece of land, and why', hintTe: 'ఒక స్థలంలో ఏమి నిర్మించవచ్చు, ఎందుకు', permission: 'check.use' },
      { section: 'apply', icon: 'ri-file-add-line', en: 'Apply', te: 'దరఖాస్తు చేయండి', hint: 'Every permission and certificate the planning office gives', hintTe: 'ప్రణాళికా కార్యాలయం ఇచ్చే అనుమతులు, ధృవపత్రాలు', permission: 'portal.use' },
      { section: 'my-land', icon: 'ri-road-map-line', en: 'Road land and rights', te: 'రోడ్డు భూమి, హక్కులు', hint: 'Land of yours a road needs, and the development rights you hold', hintTe: 'రోడ్డుకు అవసరమైన మీ భూమి, మీ అభివృద్ధి హక్కులు', permission: 'portal.use' },
      { section: 'draft-plans', icon: 'ri-discuss-line', en: 'Plans to comment on', te: 'అభ్యంతరాల కోసం ప్రణాళికలు', hint: 'New plans for the city, open for your objections', hintTe: 'మీ అభ్యంతరాల కోసం కొత్త ప్రణాళికలు', permission: 'portal.use' },
    ],
  },
];

export const TPL_NAV: TplNavGroup[] = [
  {
    key: 'day', en: 'Every day', te: 'రోజువారీ', items: [
      { section: 'home', icon: 'ri-dashboard-3-line', en: 'Home', te: 'హోమ్', hint: 'What waits for you, and where it is', permission: 'home.view' },
      { section: 'check', icon: 'ri-map-pin-range-line', en: 'Check a plot', te: 'స్థలం పరిశీలించండి', hint: 'What may be built on a piece of land, and why', permission: 'check.use' },
      { section: 'applications', icon: 'ri-file-list-3-line', en: 'Applications', te: 'దరఖాస్తులు', hint: 'Every permission and certificate asked for, by what waits longest', permission: 'cases.view' },
      { section: 'visits', icon: 'ri-map-pin-user-line', en: 'Site visits', te: 'స్థల సందర్శనలు', hint: 'Places to visit, nearest first, with a photo and the place', permission: 'visits.do' },
    ],
  },
  {
    key: 'money', en: 'Money', te: 'డబ్బు', items: [
      { section: 'collect', icon: 'ri-hand-coin-line', en: 'Collect', te: 'వసూలు', hint: 'Find an application and take its payment', permission: 'payment.collect' },
      { section: 'day-close', icon: 'ri-safe-2-line', en: 'Day close', te: 'రోజు ముగింపు', hint: 'Count the day’s cash and hand it over', permission: ['dayclose.submit', 'dayclose.verify'] },
      { section: 'receipts', icon: 'ri-bill-line', en: 'Receipts', te: 'రసీదులు', hint: 'Every receipt given, at the counter and online', permission: 'money.view' },
      { section: 'changes', icon: 'ri-exchange-funds-line', en: 'Changes to dues', te: 'బకాయి మార్పులు', hint: 'Write-offs, refunds and cancelled receipts, approved by the Commissioner', permission: ['adjust.ask', 'adjust.approve'] },
    ],
  },
  {
    key: 'plan', en: 'Plan and rules', te: 'ప్రణాళిక, నియమాలు', items: [
      { section: 'plans', icon: 'ri-map-2-line', en: 'Plans', te: 'ప్రణాళికలు', hint: 'The master plan and every change to it, from draft to approval', permission: 'plans.view' },
      { section: 'objections', icon: 'ri-discuss-line', en: 'Objections', te: 'అభ్యంతరాలు', hint: 'What people said about draft plans and notices, and the answers', permission: 'plans.view' },
      { section: 'rules', icon: 'ri-ruler-2-line', en: 'Building rules', te: 'నిర్మాణ నియమాలు', hint: 'Uses, heights, gaps and distances, each set with the day it started', permission: 'plans.view' },
      { section: 'areas', icon: 'ri-shield-check-line', en: 'Protected areas', te: 'రక్షిత ప్రాంతాలు', hint: 'Lakes, drains, monuments, lines and the distance to keep from each', permission: 'plans.view' },
      { section: 'rechecks', icon: 'ri-refresh-line', en: 'Changed answers', te: 'మారిన జవాబులు', hint: 'Applications whose answer changed when a rule or an area changed', permission: 'cases.work' },
      { section: 'roads', icon: 'ri-road-map-line', en: 'Roads', te: 'రోడ్లు', hint: 'Every road’s width today and in the plan', permission: 'plans.view' },
      { section: 'land', icon: 'ri-landscape-line', en: 'Survey numbers', te: 'సర్వే నంబర్లు', hint: 'Whose land each survey number is on record as', permission: 'plans.view' },
    ],
  },
  {
    key: 'land', en: 'Layouts and land', te: 'లేఅవుట్లు, భూమి', items: [
      { section: 'layouts', icon: 'ri-layout-grid-line', en: 'Approved layouts', te: 'ఆమోదిత లేఅవుట్లు', hint: 'Every approved layout, its plots and those still held as security', permission: 'cases.view' },
      { section: 'old-plots', icon: 'ri-file-edit-line', en: 'Old plots', te: 'పాత ప్లాట్లు', hint: 'Plots of layouts never approved, being made regular', permission: 'cases.view' },
      { section: 'street', icon: 'ri-signpost-line', en: 'Street names', te: 'వీధి పేర్లు', hint: 'Names proposed, decided by the Council, and the doors on each street', permission: 'cases.view' },
      { section: 'doors', icon: 'ri-home-7-line', en: 'Door numbers', te: 'ఇంటి నంబర్లు', hint: 'Find a door by its new or its old number', permission: 'cases.view' },
      { section: 'handoffs', icon: 'ri-share-forward-line', en: 'Sent to other modules', te: 'ఇతర విభాగాలకు పంపినవి', hint: 'New plots, towers and open spaces, and whether each was taken', permission: 'cases.view' },
    ],
  },
  {
    key: 'enforce', en: 'Enforcement', te: 'అమలు', items: [
      { section: 'violations', icon: 'ri-alarm-warning-line', en: 'Cases', te: 'కేసులు', hint: 'Unpermitted buildings, encroachments and hoardings, from the first visit to the end', permission: 'cases.view' },
      { section: 'drives', icon: 'ri-truck-line', en: 'Removal drives', te: 'తొలగింపు కార్యక్రమాలు', hint: 'Days set for clearing, with the police and the team', permission: 'cases.view' },
      { section: 'goods', icon: 'ri-archive-line', en: 'Goods taken', te: 'స్వాధీనం చేసుకున్న వస్తువులు', hint: 'What was taken away, where it is kept and until when', permission: 'cases.view' },
      { section: 'regularise', icon: 'ri-building-2-line', en: 'Regularised buildings', te: 'క్రమబద్ధీకరించిన భవనాలు', hint: 'Buildings that went a little past the rules and ask to be made regular', permission: 'cases.view' },
    ],
  },
  {
    key: 'roads', en: 'Roads and TDR', te: 'రోడ్లు, TDR', items: [
      { section: 'road-works', icon: 'ri-expand-width-line', en: 'Road widening', te: 'రోడ్ల వెడల్పు', hint: 'Each road being widened, the plots it touches and the land given', permission: 'plans.view' },
      { section: 'tdrs', icon: 'ri-exchange-box-line', en: 'Development rights', te: 'అభివృద్ధి హక్కులు', hint: 'TDR certificates: issued, sold, used and what is left', permission: 'tdr.view' },
    ],
  },
  {
    key: 'adverts', en: 'Hoardings and towers', te: 'హోర్డింగ్‌లు, టవర్లు', items: [
      { section: 'adverts', icon: 'ri-advertisement-line', en: 'Permissions', te: 'అనుమతులు', hint: 'Hoardings, banners, towers and cables, asked for and permitted', permission: 'cases.view' },
      { section: 'sites', icon: 'ri-map-pin-2-line', en: 'Hoarding sites', te: 'హోర్డింగ్ స్థలాలు', hint: 'The city’s own places for hoardings: free, asked for and taken', permission: 'cases.view' },
    ],
  },
  {
    key: 'oversee', en: 'Oversight', te: 'పర్యవేక్షణ', items: [
      { section: 'report', icon: 'ri-bar-chart-box-line', en: 'Report', te: 'నివేదిక', hint: 'Applications, enforcement, layouts, rights and money, month by month and ward by ward', permission: 'report.view' },
      { section: 'wards', icon: 'ri-community-line', en: 'Ward analysis', te: 'వార్డుల విశ్లేషణ', hint: 'What each ward has and lacks, how crowded it is and what is being built', permission: 'report.view' },
      { section: 'activity', icon: 'ri-history-line', en: 'Activity', te: 'కార్యకలాపాలు', hint: 'Who did what, and when, in Town Planning', permission: 'activity.view' },
      { section: 'messages', icon: 'ri-message-2-line', en: 'Messages sent', te: 'పంపిన సందేశాలు', hint: 'Everything applicants were told. SMS is not connected yet, so messages are kept here', permission: 'activity.view' },
      { section: 'settings', icon: 'ri-settings-3-line', en: 'Settings', te: 'సెట్టింగ్‌లు', hint: 'Fees, days and lists, each change with its reason and date', permission: 'settings.view' },
    ],
  },
];

/** Names other screens use for the same page. */
export const TPL_ALIASES: Record<string, string> = { cases: 'applications', adjustments: 'changes', case: 'applications', enforcement: 'violations', road: 'road-works', drive: 'drives', tdr: 'tdrs', plan: 'plans', streets: 'street' };
