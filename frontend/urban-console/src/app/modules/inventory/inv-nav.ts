import { TplNavGroup, TplNavItem } from '../town-planning/tpl-nav';

/** The Stores sidebar: pages grouped by kind of work, each shown only to those who hold a permission for it. */
export type InvNavItem = TplNavItem;
export type InvNavGroup = TplNavGroup;

export const INV_NAV: InvNavGroup[] = [
  {
    key: 'day', en: 'Every day', te: 'రోజువారీ', items: [
      { section: 'home', icon: 'ri-dashboard-3-line', en: 'Home', te: 'హోమ్', hint: 'What is running out, and what waits for you', permission: 'home.view' },
      { section: 'requests', icon: 'ri-file-list-3-line', en: 'Requests', te: 'అభ్యర్థనలు', hint: 'Material asked for, from the day it was asked to the job it was used on', permission: ['request.view', 'request.approve', 'request.ask'] },
      { section: 'slips', icon: 'ri-hand-coin-line', en: 'Give and return', te: 'ఇవ్వడం, తిరిగి తీసుకోవడం', hint: 'Scan a label or a number, give what is ready and take back what was not used', permission: 'request.view' },
      { section: 'at-jobs', icon: 'ri-tools-line', en: 'At the works', te: 'పనుల వద్ద', hint: 'Material given out and not yet used or returned, job by job', permission: 'request.view' },
      { section: 'receipts', icon: 'ri-inbox-archive-line', en: 'Goods received', te: 'అందిన సరుకులు', hint: 'What suppliers brought: counted by one person, inspected by another, then stock', permission: ['goods.receive', 'goods.inspect', 'buy.view'] },
    ],
  },
  {
    key: 'stock', en: 'Stock', te: 'నిల్వ', items: [
      { section: 'items', icon: 'ri-price-tag-3-line', en: 'Items', te: 'వస్తువులు', hint: 'Everything the stores keep: how much there is, and how long it will last', permission: 'items.view' },
      { section: 'stores', icon: 'ri-store-3-line', en: 'Stores', te: 'స్టోర్లు', hint: 'Each store, its shelves, its labels and who keeps it', permission: 'stock.view' },
      { section: 'stock', icon: 'ri-archive-stack-line', en: 'On the shelves', te: 'అరలలో', hint: 'What lies on each shelf, by lot and last day', permission: 'stock.view' },
      { section: 'moves', icon: 'ri-truck-line', en: 'Between stores', te: 'స్టోర్ల మధ్య', hint: 'Stock sent from one store to another, on the way and received', permission: 'stock.move' },
      { section: 'expiry', icon: 'ri-hourglass-line', en: 'Last days', te: 'గడువు తేదీలు', hint: 'Stock that will go bad: what to use first, send where it is needed or write off', permission: 'stock.view' },
    ],
  },
  {
    key: 'buying', en: 'Buying', te: 'కొనుగోలు', items: [
      { section: 'plan', icon: 'ri-calendar-todo-line', en: 'Plan', te: 'ప్రణాళిక', hint: 'What to buy now, how much to keep of each item, and what the year will need', permission: 'buy.view' },
      { section: 'purchases', icon: 'ri-shopping-cart-2-line', en: 'Purchases', te: 'కొనుగోళ్లు', hint: 'Each purchase, how the rules say it is bought, its offers and its approval', permission: 'buy.view' },
      { section: 'orders', icon: 'ri-file-paper-2-line', en: 'Orders', te: 'ఆర్డర్లు', hint: 'Orders placed with suppliers, what has come and what is late', permission: ['buy.view', 'goods.receive'] },
    ],
  },
  {
    key: 'people', en: 'People and vehicles', te: 'సిబ్బంది, వాహనాలు', items: [
      { section: 'workers', icon: 'ri-shield-user-line', en: 'Safety gear', te: 'భద్రతా సామగ్రి', hint: 'What each worker is due, what they were given and when the next falls due', permission: 'workers.view' },
      { section: 'tools', icon: 'ri-hammer-line', en: 'Tools', te: 'పనిముట్లు', hint: 'Each tool by its number: who has it, and when it is to be back', permission: ['tools.manage', 'workers.view'] },
      { section: 'vehicles', icon: 'ri-gas-station-line', en: 'Fuel', te: 'ఇంధనం', hint: 'What each vehicle takes, against how far it ran', permission: ['fuel.view', 'fuel.fill'] },
    ],
  },
  {
    key: 'checks', en: 'Checks', te: 'తనిఖీలు', items: [
      { section: 'counts', icon: 'ri-list-check-3', en: 'Counts', te: 'లెక్కింపులు', hint: 'What lies on the shelves, counted without seeing the books, and every difference explained', permission: ['count.plan', 'count.do', 'report.view'] },
      { section: 'corrections', icon: 'ri-scales-line', en: 'Corrections', te: 'సవరణలు', hint: 'Damaged, expired or missing stock to be written off, each approved by someone else', permission: ['correct.ask', 'correct.approve'] },
      { section: 'disposals', icon: 'ri-recycle-line', en: 'Disposal', te: 'తొలగింపు', hint: 'What the city no longer needs: the board’s decision, the sale and the money it brought', permission: 'disposal.view' },
      { section: 'ledger', icon: 'ri-book-read-line', en: 'Every movement', te: 'ప్రతి కదలిక', hint: 'The stock register: what came in, what went out, where to and who did it', permission: 'stock.view' },
    ],
  },
  {
    key: 'oversee', en: 'Oversight', te: 'పర్యవేక్షణ', items: [
      { section: 'report', icon: 'ri-bar-chart-box-line', en: 'Report', te: 'నివేదిక', hint: 'What the stock is worth, what ran out, how requests were met and how things were bought', permission: 'report.view' },
      { section: 'activity', icon: 'ri-history-line', en: 'Activity', te: 'కార్యకలాపాలు', hint: 'Who did what, and when, in the stores', permission: 'activity.view' },
      { section: 'messages', icon: 'ri-message-2-line', en: 'Messages sent', te: 'పంపిన సందేశాలు', hint: 'What people were told about their requests. SMS is not connected yet, so messages are kept here', permission: 'activity.view' },
      { section: 'settings', icon: 'ri-settings-3-line', en: 'Settings', te: 'సెట్టింగ్‌లు', hint: 'How stock is valued, who approves what, and every limit, each change with its reason and date', permission: 'settings.view' },
    ],
  },
];

/** Names other screens use for the same page. */
export const INV_ALIASES: Record<string, string> = { request: 'requests', slip: 'slips', transfer: 'moves', transfers: 'moves', item: 'items', store: 'stores', correction: 'corrections', purchase: 'purchases', order: 'orders', receipt: 'receipts', 'to-buy': 'plan', vehicle: 'vehicles', worker: 'workers', tool: 'tools', count: 'counts', disposal: 'disposals' };
