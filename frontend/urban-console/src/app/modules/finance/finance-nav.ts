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
      { section: 'money-map', icon: 'ri-flow-chart', en: 'Money map', te: 'డబ్బు పటం', permission: 'cashbook.view',
        hint: 'Since 1 April: where money came from, which fund holds it, and what it was spent on' },
      { section: 'vouchers', icon: 'ri-file-list-3-line', en: 'Vouchers', te: 'వోచర్లు', permission: 'voucher.view',
        hint: 'Every entry in the books, from draft to posted' },
      { section: 'approvals', icon: 'ri-checkbox-circle-line', en: 'Approvals', te: 'ఆమోదాలు', permission: 'voucher.approve',
        hint: 'Vouchers, bills, payment orders and advances waiting for your decision' },
      { section: 'ledger', icon: 'ri-book-open-line', en: 'Ledger', te: 'లెడ్జర్', permission: 'books.view',
        hint: 'Every entry of one account, with the running balance' },
      { section: 'cashbook', icon: 'ri-bank-line', en: 'Cash and bank book', te: 'నగదు, బ్యాంకు పుస్తకం', permission: 'cashbook.view',
        hint: 'What is held in cash and at each bank, entry by entry' },
      { section: 'trial-balance', icon: 'ri-scales-3-line', en: 'Trial balance', te: 'ట్రయల్ బ్యాలెన్స్', permission: 'books.view',
        hint: 'Every account’s balance; the debit and credit sides must agree' },
    ],
  },
  {
    key: 'incoming', en: 'Credits', te: 'క్రెడిట్',
    items: [
      { section: 'postings', icon: 'ri-download-2-line', en: 'Module postings', te: 'మాడ్యూల్ నమోదులు', permission: 'postings.view',
        hint: 'Money billed and collected in the other modules, posted into the books' },
      { section: 'banking', icon: 'ri-bank-card-line', en: 'Bank deposits', te: 'బ్యాంకు జమలు', permission: 'banking.view',
        hint: 'Counted collections taken to the bank, and online money settled' },
      { section: 'deposits', icon: 'ri-shield-check-line', en: 'Refundable deposits', te: 'తిరిగి చెల్లించే డిపాజిట్లు', permission: 'deposits.view',
        hint: 'Earnest money, security and retention held, and the deposits Water and User Charges hold' },
    ],
  },
  {
    key: 'outgoing', en: 'Debits', te: 'డెబిట్',
    items: [
      { section: 'budget', icon: 'ri-calculator-line', en: 'Budget', te: 'బడ్జెట్', permission: 'budget.view',
        hint: 'Estimates, what is spent and set aside, and what is still free' },
      { section: 'bills', icon: 'ri-bill-line', en: 'Bills', te: 'బిల్లులు', permission: 'bills.view',
        hint: 'Bills from entry through pre-audit to payment' },
      { section: 'payments', icon: 'ri-send-plane-line', en: 'Payments', te: 'చెల్లింపులు', permission: 'payments.view',
        hint: 'What is waiting to be paid, payment orders, and what was deducted' },
      { section: 'advances', icon: 'ri-hand-coin-line', en: 'Advances and imprest', te: 'అడ్వాన్సులు, ఇంప్రెస్ట్', permission: 'advances.view',
        hint: 'Money given in advance and what is still to come back' },
      { section: 'vendors', icon: 'ri-contacts-book-line', en: 'Payees', te: 'చెల్లింపుదారులు', permission: 'vendors.view',
        hint: 'Contractors, suppliers, advocates, utilities and staff who are paid' },
    ],
  },
  {
    key: 'closing', en: 'Banking and closing', te: 'బ్యాంకు, ముగింపు',
    items: [
      { section: 'reconciliation', icon: 'ri-arrow-left-right-line', en: 'Bank reconciliation', te: 'బ్యాంకు సమన్వయం', permission: 'reconcile.view',
        hint: 'Bank statements against the books, line by line' },
      { section: 'closing', icon: 'ri-lock-2-line', en: 'Month and year close', te: 'నెల, సంవత్సర ముగింపు', permission: 'close.view',
        hint: 'What stands between the books and closing them' },
      { section: 'statements', icon: 'ri-file-chart-line', en: 'Financial statements', te: 'ఆర్థిక నివేదికలు', permission: 'statements.view',
        hint: 'Income and expenditure, balance sheet, receipts and payments, cash flow' },
      { section: 'consolidation', icon: 'ri-organization-chart', en: 'Offices together', te: 'కార్యాలయాల ఏకీకరణ', permission: 'statements.view',
        hint: 'Each office’s accounts side by side, and the city’s once what they owe each other is taken out' },
    ],
  },
  {
    key: 'statutory', en: 'Assets and statutory', te: 'ఆస్తులు, చట్టబద్ధ లెక్కలు',
    items: [
      { section: 'grants', icon: 'ri-medal-line', en: 'Grants', te: 'గ్రాంట్లు', permission: 'grants.view',
        hint: 'Grants received, spending charged to them and utilisation certificates' },
      { section: 'payroll', icon: 'ri-team-line', en: 'Payroll', te: 'వేతనాలు', permission: 'payroll.view',
        hint: 'Pay runs checked against the budget, passed into the books and paid' },
      { section: 'staff-liabilities', icon: 'ri-user-heart-line', en: 'Pension and leave', te: 'పింఛను, సెలవు బాధ్యతలు', permission: 'payroll.view',
        hint: 'What is set aside for pension and leave, and claims paid from it' },
      { section: 'assets', icon: 'ri-building-2-line', en: 'Fixed assets', te: 'స్థిరాస్తులు', permission: 'assets.view',
        hint: 'What the city owns, what it cost and what it stands at' },
      { section: 'borrowings', icon: 'ri-exchange-funds-line', en: 'Loans and investments', te: 'రుణాలు, పెట్టుబడులు', permission: 'treasury.view',
        hint: 'Money borrowed and invested, with repayments and interest' },
      { section: 'stock', icon: 'ri-archive-line', en: 'Stores value', te: 'నిల్వల విలువ', permission: 'stock.view',
        hint: 'What the stores hold, at weighted average cost, against the books' },
      { section: 'gst', icon: 'ri-government-line', en: 'GST', te: 'జీఎస్టీ', permission: 'gst.view',
        hint: 'Tax invoices, input credit, monthly returns and GST deducted' },
    ],
  },
  {
    key: 'oversight', en: 'Oversight', te: 'పర్యవేక్షణ',
    items: [
      { section: 'health', icon: 'ri-heart-pulse-line', en: 'Financial health', te: 'ఆర్థిక ఆరోగ్యం', permission: 'insights.view',
        hint: 'The Financial Health Index with cash, budget, collections, bills and debt' },
      { section: 'audit', icon: 'ri-file-search-line', en: 'Audit', te: 'ఆడిట్', permission: 'audit.view',
        hint: 'Audit queries and objections, and vouchers drawn for checking' },
      { section: 'publication', icon: 'ri-global-line', en: 'Publication of accounts', te: 'ఖాతాల ప్రచురణ', permission: 'publication.view',
        hint: 'Accounts made public, and Finance Commission conditions' },
      { section: 'rating', icon: 'ri-award-line', en: 'Credit rating', te: 'క్రెడిట్ రేటింగ్', permission: 'rating.view',
        hint: 'The data pack from the books, rating exercises and agency queries' },
      { section: 'bonds', icon: 'ri-stock-line', en: 'Municipal bonds', te: 'మునిసిపల్ బాండ్లు', permission: 'bonds.view',
        hint: 'Bonds from proposal to redemption, with their escrow and calendar' },
    ],
  },
  {
    key: 'setup', en: 'Setup', te: 'అమరిక',
    items: [
      { section: 'chart', icon: 'ri-node-tree', en: 'Chart of accounts', te: 'ఖాతాల పట్టిక', permission: 'masters.view',
        hint: 'The accounts money is recorded under' },
      { section: 'funds', icon: 'ri-safe-2-line', en: 'Funds and functions', te: 'నిధులు, విధులు', permission: 'masters.view',
        hint: 'Whose money it is, and what civic function it is for' },
      { section: 'offices', icon: 'ri-community-line', en: 'Offices and codes', te: 'కార్యాలయాలు, కోడ్లు', permission: 'masters.view',
        hint: 'Offices that keep their own accounts, who answers for money, and what a voucher must carry' },
      { section: 'account-codes', icon: 'ri-price-tag-3-line', en: 'Codes for modules', te: 'మాడ్యూల్ ఖాతా కోడ్లు', permission: 'masters.view',
        hint: 'The account each module’s money goes to, for every department to read' },
      { section: 'banks', icon: 'ri-bank-line', en: 'Bank accounts', te: 'బ్యాంకు ఖాతాలు', permission: 'masters.view',
        hint: 'The city’s bank accounts and the ledger account behind each' },
      { section: 'posting-setup', icon: 'ri-settings-3-line', en: 'Posting setup', te: 'నమోదు అమరికలు', permission: 'postings.view',
        hint: 'Which account each kind of module money goes to' },
      { section: 'bill-setup', icon: 'ri-percent-line', en: 'Bills and deductions', te: 'బిల్లులు, కోతలు', permission: 'bills.setup',
        hint: 'The budget rule, pre-audit points and deductions made from bills' },
      { section: 'years', icon: 'ri-calendar-line', en: 'Financial years', te: 'ఆర్థిక సంవత్సరాలు', permission: 'masters.view',
        hint: 'Open years, load opening balances and close months' },
    ],
  },
];
