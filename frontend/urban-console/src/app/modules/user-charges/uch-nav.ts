/**
 * The User Charges sidebar: pages grouped by kind of work, each shown only to those who hold a permission for it. A citizen and a parking
 * contractor have the same sidebar with their own few pages.
 */
export interface UchNavItem {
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

export interface UchNavGroup { key: string; en: string; te: string; items: UchNavItem[] }

export const UCH_CITIZEN_NAV: UchNavGroup[] = [
  {
    key: 'mine', en: 'My city services', te: 'నా నగర సేవలు', items: [
      { section: 'mine', icon: 'ri-home-4-line', en: 'My charges', te: 'నా రుసుములు', hint: 'What you owe, your bills and what is coming up', hintTe: 'మీరు చెల్లించాల్సింది, బిల్లులు, రాబోయేవి', permission: 'portal.use' },
      { section: 'book', icon: 'ri-calendar-check-line', en: 'Book a place', te: 'స్థలం బుక్ చేయండి', hint: 'Parks, grounds and halls: see the free days, ask and pay', hintTe: 'పార్కులు, మైదానాలు, హాళ్లు: ఖాళీ రోజులు చూసి బుక్ చేయండి', permission: 'portal.use' },
      { section: 'road', icon: 'ri-road-map-line', en: 'Use a road', te: 'రహదారి అనుమతి', hint: 'Processions, pandals, rallies and shoots on a public road', hintTe: 'ఊరేగింపులు, మండపాలు, ర్యాలీలు, చిత్రీకరణలు', permission: 'portal.use' },
      { section: 'park', icon: 'ri-parking-box-line', en: 'Parking', te: 'పార్కింగ్', hint: 'Find a free bay, park by phone, passes and fines', hintTe: 'ఖాళీ స్థలం, ఫోన్‌తో పార్కింగ్, పాసులు, జరిమానాలు', permission: 'portal.use' },
      { section: 'pickup', icon: 'ri-truck-line', en: 'Waste pickup', te: 'చెత్త సేకరణ', hint: 'Debris, garden waste and old furniture fetched from your door', hintTe: 'నిర్మాణ వ్యర్థాలు, తోట చెత్త, పాత ఫర్నిచర్ మీ ఇంటి నుండి', permission: 'portal.use' },
    ],
  },
];

export const UCH_CONTRACTOR_NAV: UchNavGroup[] = [
  {
    key: 'lots', en: 'Parking contractor', te: 'పార్కింగ్ కాంట్రాక్టర్', items: [
      { section: 'my-lots', icon: 'ri-parking-box-line', en: 'My parking lots', te: 'నా పార్కింగ్ స్థలాలు', hint: 'Send each day’s collection and pay the city its share', permission: 'parking.contract' },
      { section: 'returns', icon: 'ri-file-list-3-line', en: 'Daily returns', te: 'రోజువారీ వివరాలు', hint: 'What was sent for each day', permission: 'parking.contract' },
      { section: 'leases', icon: 'ri-bill-line', en: 'Monthly bills', te: 'నెలవారీ బిల్లులు', hint: 'What is owed to the city for each month', permission: 'parking.contract' },
    ],
  },
];

export const UCH_NAV: UchNavGroup[] = [
  {
    key: 'day', en: 'Every day', te: 'రోజువారీ', items: [
      { section: 'home', icon: 'ri-dashboard-3-line', en: 'Home', te: 'హోమ్', hint: 'What waits for you, and how the month is going', permission: 'home.view' },
      { section: 'attend', icon: 'ri-parking-box-line', en: 'Park a vehicle', te: 'వాహనం పార్క్', hint: 'Give a ticket, or let a vehicle out', permission: 'parking.attend' },
      { section: 'collect', icon: 'ri-hand-coin-line', en: 'Collect', te: 'వసూలు', hint: 'Find anything that is owed and take the payment', permission: ['payment.collect', 'payment.field'] },
      { section: 'day-close', icon: 'ri-safe-2-line', en: 'Day close', te: 'రోజు ముగింపు', hint: 'Count the day’s cash and hand it over', permission: ['dayclose.submit', 'dayclose.verify'] },
      { section: 'receipts', icon: 'ri-bill-line', en: 'Receipts', te: 'రసీదులు', hint: 'Every receipt given, at counters, in the field and online', permission: ['money.view', 'payment.field'] },
    ],
  },
  {
    key: 'waste', en: 'Waste charges', te: 'చెత్త రుసుములు', items: [
      { section: 'accounts', icon: 'ri-home-gear-line', en: 'Accounts', te: 'ఖాతాలు', hint: 'Homes, shops and vendors who are billed, kept in step with Property Tax and Trade Licences', permission: 'users.view' },
      { section: 'bills', icon: 'ri-file-text-line', en: 'Bills', te: 'బిల్లులు', hint: 'Raise the month’s bills and see who has paid', permission: 'bills.view' },
      { section: 'missed', icon: 'ri-calendar-event-line', en: 'Days missed', te: 'సేకరించని రోజులు', hint: 'Days waste was not collected; the next bill takes them off', permission: 'service.record' },
      { section: 'differences', icon: 'ri-git-merge-line', en: 'Differences', te: 'తేడాలు', hint: 'Places to stay whose rooms or beds differ between registers', permission: 'bulk.manage' },
      { section: 'bulk', icon: 'ri-recycle-line', en: 'Big generators', te: 'పెద్ద ఉత్పత్తిదారులు', hint: 'Who makes a lot of waste, what they do with it, and their checks', permission: ['bulk.manage', 'home.view'] },
      { section: 'rates', icon: 'ri-price-tag-2-line', en: 'Rates', te: 'రేట్లు', hint: 'What each kind of user pays, by Council resolution', permission: 'rates.view' },
    ],
  },
  {
    key: 'recover', en: 'Dues and disputes', te: 'బకాయిలు, వివాదాలు', items: [
      { section: 'overdue', icon: 'ri-timer-flash-line', en: 'Overdue', te: 'గడువు దాటినవి', hint: 'Who is late, and the notice each is due', permission: 'recovery.manage' },
      { section: 'notices', icon: 'ri-mail-send-line', en: 'Notices', te: 'నోటీసులు', hint: 'Reminders and notices sent', permission: ['recovery.manage', 'home.view'] },
      { section: 'cases', icon: 'ri-auction-line', en: 'Cases', te: 'కేసులు', hint: 'Dues, damage and appeals sent to the legal desk, and how each ended', permission: ['recovery.manage', 'home.view'] },
      { section: 'concessions', icon: 'ri-hand-heart-line', en: 'Concessions', te: 'రాయితీలు', hint: 'Who asked for a lower charge, with their proof', permission: ['concession.ask', 'concession.decide', 'home.view'] },
      { section: 'disputes', icon: 'ri-feedback-line', en: 'Disputes', te: 'వివాదాలు', hint: 'Charges people say are wrong, from the grievance desk', permission: ['dispute.decide', 'home.view'] },
      { section: 'changes', icon: 'ri-exchange-funds-line', en: 'Changes to dues', te: 'బకాయి మార్పులు', hint: 'Write-offs, refunds and cancelled receipts, approved by the Commissioner', permission: ['adjust.ask', 'adjust.approve'] },
    ],
  },
  {
    key: 'street', en: 'On the street', te: 'వీధిలో', items: [
      { section: 'fines', icon: 'ri-error-warning-line', en: 'Spot fines', te: 'జరిమానాలు', hint: 'Littering, burning and dumping, with a photo and the place', permission: 'fines.view' },
      { section: 'pickups', icon: 'ri-truck-line', en: 'Pickups', te: 'సేకరణలు', hint: 'Debris and bulky waste asked to be fetched', permission: 'pickups.view' },
      { section: 'vending', icon: 'ri-store-2-line', en: 'Street vending', te: 'వీధి వ్యాపారం', hint: 'Today’s fee from time-shared markets, and who owes', permission: 'vending.view' },
      { section: 'orders', icon: 'ri-tools-line', en: 'Work for events', te: 'కార్యక్రమాల పనులు', hint: 'Cleaning, lights and barricades that events need', permission: ['orders.do', 'events.view'] },
    ],
  },
  {
    key: 'space', en: 'Places and roads', te: 'స్థలాలు, రహదారులు', items: [
      { section: 'spaces', icon: 'ri-community-line', en: 'Places to book', te: 'బుక్ చేసే స్థలాలు', hint: 'Parks, grounds and halls, their prices and their calendar', permission: 'spaces.view' },
      { section: 'bookings', icon: 'ri-calendar-check-line', en: 'Bookings', te: 'బుకింగ్‌లు', hint: 'Requests to decide, bookings coming up and places to check afterwards', permission: 'spaces.view' },
      { section: 'events', icon: 'ri-road-map-line', en: 'Road permits', te: 'రహదారి అనుమతులు', hint: 'Processions, pandals and shoots on public roads', permission: 'events.view' },
      { section: 'committees', icon: 'ri-team-line', en: 'Festival committees', te: 'ఉత్సవ కమిటీలు', hint: 'Committees with a standing permit for the same place every year', permission: 'events.view' },
    ],
  },
  {
    key: 'parking', en: 'Parking', te: 'పార్కింగ్', items: [
      { section: 'parking', icon: 'ri-parking-line', en: 'Parking places', te: 'పార్కింగ్ స్థలాలు', hint: 'Every lot and row of bays, and how full it is now', permission: 'parking.view' },
      { section: 'tickets', icon: 'ri-coupon-3-line', en: 'Tickets', te: 'టికెట్లు', hint: 'Vehicles inside, those over their time, and those that left', permission: 'parking.view' },
      { section: 'passes', icon: 'ri-vip-crown-line', en: 'Passes', te: 'పాసులు', hint: 'Monthly and yearly passes and residents’ permits', permission: 'parking.manage' },
      { section: 'parking-fines', icon: 'ri-alarm-warning-line', en: 'Fines and towing', te: 'జరిమానాలు, టోయింగ్', hint: 'Vehicles fined, clamped or towed, and given back', permission: 'parking.enforce' },
      { section: 'leases', icon: 'ri-contract-line', en: 'Contractors', te: 'కాంట్రాక్టర్లు', hint: 'Lots run by contractors: close each month and see what they owe', permission: 'parking.manage' },
      { section: 'returns', icon: 'ri-file-list-3-line', en: 'Contractors’ returns', te: 'కాంట్రాక్టర్ల వివరాలు', hint: 'What each contractor reported for each day', permission: 'parking.manage' },
      { section: 'parking-rates', icon: 'ri-price-tag-3-line', en: 'Parking prices', te: 'పార్కింగ్ ధరలు', hint: 'By zone and kind of vehicle, by resolution', permission: ['parking.manage', 'home.view'] },
    ],
  },
  {
    key: 'oversee', en: 'Oversight', te: 'పర్యవేక్షణ', items: [
      { section: 'report', icon: 'ri-bar-chart-box-line', en: 'Report', te: 'నివేదిక', hint: 'Billed and received, ward by ward and source by source', permission: 'home.view' },
      { section: 'activity', icon: 'ri-history-line', en: 'Activity', te: 'కార్యకలాపాలు', hint: 'Who did what, and when, in every part of User Charges', permission: 'activity.view' },
      { section: 'messages', icon: 'ri-message-2-line', en: 'Messages sent', te: 'పంపిన సందేశాలు', hint: 'Every bill, receipt, reminder and decision people were told of. SMS is not connected yet, so messages are written down here and not delivered', permission: 'activity.view' },
      { section: 'settings', icon: 'ri-settings-3-line', en: 'Settings', te: 'సెట్టింగ్‌లు', hint: 'Fees, days and lists, each change with its reason and date', permission: 'settings.view' },
    ],
  },
];

/** Names other screens use for the same page. */
export const UCH_ALIASES: Record<string, string> = { recovery: 'overdue', adjustments: 'changes' };
