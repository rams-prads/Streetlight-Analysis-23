/**
 * The Trade Licences sidebar, laid out like Finance: screens grouped by kind of work, each shown only to the roles that hold
 * a permission for it. Menu and page titles are in English and Telugu. The Commissioner's Home is the city by licensed share, so
 * its line under the title differs (cityHint).
 */
export interface TrlNavItem {
  section: string;
  icon: string;
  en: string;
  te: string;
  /** One line under the page title. */
  hint: string;
  /** The line instead, for someone whose home is the city view (home.city). */
  cityHint?: string;
  /** The item shows for anyone holding one of these. */
  permission: string | string[];
  /** A page outside Trade Licences (the City Map), opened instead of a section. */
  route?: string;
  query?: Record<string, string>;
}

export interface TrlNavGroup {
  key: string;
  en: string;
  te: string;
  items: TrlNavItem[];
}

/** The trader's menu: the same sidebar as everyone else, with only their own three pages. */
export const TRL_TRADER_NAV: TrlNavGroup[] = [
  {
    key: 'citizen', en: 'Citizen', te: 'పౌరులు',
    items: [
      { section: 'mine', icon: 'ri-home-4-line', en: 'My licences', te: 'నా లైసెన్సులు', permission: 'portal.use',
        hint: 'Your licences, your applications and anything due' },
      { section: 'apply', icon: 'ri-add-circle-line', en: 'Apply for a licence', te: 'లైసెన్సుకు దరఖాస్తు', permission: 'portal.use',
        hint: 'Most shops get their licence the moment they pay. Trades that need an inspection hear within the days shown against them.' },
      { section: 'check', icon: 'ri-qr-scan-2-line', en: 'Check a licence', te: 'లైసెన్సు తనిఖీ', permission: 'portal.use',
        hint: "Type the number printed on a licence, or scan its code with a phone's camera." },
      { section: 'map', route: '/gis', icon: 'ri-map-2-line', en: 'City Map', te: 'నగర పటం', permission: 'portal.use',
        hint: 'Your properties on the city map' },
    ],
  },
];

export const TRL_NAV: TrlNavGroup[] = [
  {
    key: 'licensing', en: 'Licensing', te: 'లైసెన్సింగ్',
    items: [
      { section: 'home', icon: 'ri-home-4-line', en: 'Home', te: 'ముఖ్య పేజీ', permission: 'renewals.view',
        hint: 'The renewal season, and what needs you today', cityHint: 'How much of the city holds a licence, ward by ward' },
      { section: 'applications', icon: 'ri-inbox-line', en: 'Applications', te: 'దరఖాస్తులు', permission: 'applications.view',
        hint: 'Applications waiting for a decision, fewest days left first' },
      { section: 'trades', icon: 'ri-store-2-line', en: 'Trades', te: 'వ్యాపారాలు', permission: 'register.view',
        hint: 'Every establishment the city has licensed, and whether its licence is in force' },
      { section: 'renewals', icon: 'ri-refresh-line', en: 'Renewals', te: 'పునరుద్ధరణలు', permission: 'renewals.view',
        hint: 'Who has not renewed, what they owe, and next season' },
      { section: 'hearings', icon: 'ri-scales-3-line', en: 'Hearings', te: 'విచారణలు', permission: 'cases.view',
        hint: 'Show-cause notices and revision petitions, heard by the Commissioner' },
      { section: 'counter', icon: 'ri-safe-2-line', en: 'Counter', te: 'కౌంటర్', permission: ['counter.collect', 'dayclose.verify'],
        hint: 'Fees taken at the licensing counter today, and the day-end close of its cash' },
      { section: 'enterprises', icon: 'ri-building-4-line', en: 'Enterprises', te: 'పరిశ్రమలు, స్టార్టప్‌లు', permission: 'enterprise.view',
        hint: 'Registration numbers to look up, and applications from the state single window' },
      { section: 'shared', icon: 'ri-share-forward-line', en: 'Told to departments', te: 'ఇతర విభాగాలకు సమాచారం', permission: 'publish.view',
        hint: 'What Property Tax, Water, Fire NOC and User Charges did with each licence' },
    ],
  },
  {
    key: 'field', en: 'In the field', te: 'క్షేత్ర స్థాయిలో',
    items: [
      { section: 'map', route: '/gis', query: { view: 'licences' }, icon: 'ri-map-2-line', en: 'City Map', te: 'నగర పటం', permission: 'map.view',
        hint: 'Licensed trades on the city map' },
      { section: 'unlicensed', icon: 'ri-search-eye-line', en: 'Unlicensed trades', te: 'లైసెన్స్ లేని వ్యాపారాలు', permission: 'unlicensed.view',
        hint: 'Places other records say may be trading without a licence, and the monthly drive that checks them' },
      { section: 'inspections', icon: 'ri-clipboard-line', en: 'Inspections', te: 'తనిఖీలు', permission: 'inspections.view',
        hint: 'Visits to risky trades by their risk and the drive visits, with the report from each' },
      { section: 'vending', icon: 'ri-store-3-line', en: 'Street vending', te: 'వీధి వ్యాపారం', permission: 'vending.view',
        hint: 'Zones and the lottery, vendors and the Town Vending Committee, and enforcement in the street' },
    ],
  },
  {
    key: 'rules', en: 'Rules and reports', te: 'నియమాలు, నివేదికలు',
    items: [
      { section: 'fees', icon: 'ri-table-line', en: 'Fee schedule', te: 'రుసుము పట్టిక', permission: 'fees.view',
        hint: 'What a trade pays and why: the rates in force, the rates to come, and a calculator' },
      { section: 'options', icon: 'ri-settings-3-line', en: 'Renewals and GST', te: 'పునరుద్ధరణ, జీఎస్టీ', permission: 'options.view',
        hint: 'Self-renewal, paying for several years, reminders, and GST on each fee' },
      { section: 'classes', icon: 'ri-list-settings-line', en: 'Trades and classes', te: 'వ్యాపార తరగతులు', permission: 'fees.view',
        hint: 'The trades the city licenses, the fee class of each, and how its licence is decided' },
      { section: 'reports', icon: 'ri-bar-chart-box-line', en: 'Reports', te: 'నివేదికలు', permission: 'reports.view',
        hint: 'How much of the city holds a licence, by ward, by trade and by road width' },
    ],
  },
];
