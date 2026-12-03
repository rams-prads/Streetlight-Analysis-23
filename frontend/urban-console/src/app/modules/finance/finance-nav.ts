/**
 * The Finance sidebar, laid out like Property Tax and Water: screens grouped by kind of work, each shown only to the roles
 * that hold the permission for it. Only screens that work are listed; later phases add theirs. Menu and page titles are in
 * English and Telugu.
 */
export interface FinNavItem {
  section: string;
  icon: string;
  en: string;
  te: string;
  /** One line under the page title. */
  hint: string;
  permission: string;
}

export interface FinNavGroup {
  key: string;
  en: string;
  te: string;
  items: FinNavItem[];
}

export const FIN_HOME: FinNavItem = {
  section: 'home', icon: 'ri-home-5-line', en: 'Overview', te: 'అవలోకనం', permission: 'masters.view', hint: '',
};

export const FIN_NAV: FinNavGroup[] = [
  {
    key: 'books', en: 'Books', te: 'ఖాతా పుస్తకాలు',
    items: [
      { section: 'vouchers', icon: 'ri-file-list-3-line', en: 'Vouchers', te: 'వోచర్లు', permission: 'voucher.view',
        hint: 'Every entry in the books, from draft to posted' },
      { section: 'approvals', icon: 'ri-checkbox-circle-line', en: 'Approvals', te: 'ఆమోదాలు', permission: 'voucher.approve',
        hint: 'Vouchers waiting for a second person' },
      { section: 'ledger', icon: 'ri-book-open-line', en: 'Ledger', te: 'లెడ్జర్', permission: 'books.view',
        hint: 'Every entry of one account, with the running balance' },
      { section: 'cashbook', icon: 'ri-bank-line', en: 'Cash and bank book', te: 'నగదు, బ్యాంకు పుస్తకం', permission: 'cashbook.view',
        hint: 'What is held in cash and at each bank, entry by entry' },
      { section: 'trial-balance', icon: 'ri-scales-3-line', en: 'Trial balance', te: 'ట్రయల్ బ్యాలెన్స్', permission: 'books.view',
        hint: 'Every account’s balance; the debit and credit sides must agree' },
    ],
  },
  {
    key: 'setup', en: 'Setup', te: 'అమరిక',
    items: [
      { section: 'chart', icon: 'ri-node-tree', en: 'Chart of accounts', te: 'ఖాతాల పట్టిక', permission: 'masters.view',
        hint: 'The accounts money is recorded under' },
      { section: 'funds', icon: 'ri-safe-2-line', en: 'Funds and functions', te: 'నిధులు, విధులు', permission: 'masters.view',
        hint: 'Whose money it is, and what civic function it is for' },
      { section: 'years', icon: 'ri-calendar-line', en: 'Financial years', te: 'ఆర్థిక సంవత్సరాలు', permission: 'masters.view',
        hint: 'Open years, load opening balances and close months' },
    ],
  },
];
