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
    key: 'oversee', en: 'Oversight', te: 'పర్యవేక్షణ', items: [
      { section: 'activity', icon: 'ri-history-line', en: 'Activity', te: 'కార్యకలాపాలు', hint: 'Who did what, and when, in Town Planning', permission: 'activity.view' },
      { section: 'messages', icon: 'ri-message-2-line', en: 'Messages sent', te: 'పంపిన సందేశాలు', hint: 'Everything applicants were told. SMS is not connected yet, so messages are kept here', permission: 'activity.view' },
      { section: 'settings', icon: 'ri-settings-3-line', en: 'Settings', te: 'సెట్టింగ్‌లు', hint: 'Fees, days and lists, each change with its reason and date', permission: 'settings.view' },
    ],
  },
];

/** Names other screens use for the same page. */
export const TPL_ALIASES: Record<string, string> = { cases: 'applications', adjustments: 'changes', case: 'applications', enforcement: 'applications', road: 'roads', plan: 'plans' };
