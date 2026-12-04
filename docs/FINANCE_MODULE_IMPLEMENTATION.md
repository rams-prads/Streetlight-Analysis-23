# Module 4: Finance & Accounting (FIN)

The single general ledger of the city. Requirements: SRS v2 section 16 (processes FIN-F01 to F30, requirements FIN-FR-001 to 030), Technical Architecture v2 section 18.4. UI rules: [PUROJAS_DESIGN_SYSTEM.md](PUROJAS_DESIGN_SYSTEM.md).

## Build phases

| Phase | Scope | Processes | State |
|---|---|---|---|
| 1. Books | Chart of accounts, funds, functions, years and months, maker-checker vouchers, opening balances, ledger, cash and bank book, trial balance | F01, F02 (funds) | Built |
| 2. Money in | Daily summary vouchers from Property Tax and Water, exceptions, bank deposits (adds day-close-to-bank to Water), receipt realisation, deposit register, bank accounts | F07–F10 | Built |
| 3. Money out | Vendors, budget and budget control, bills with deductions, two-person payments, advances and imprest | F03–F05, F11–F14 | Built |
| 4. Banking and closing | Bank statements and reconciliation, month-end checks and accruals, year-end close with provisions, the four financial statements | F22–F25 | Built |
| 5. Statutory and assets | Grants, payroll posting, fixed assets, borrowings, stock value, GST and GST TDS | F06, F15–F21 | Built |
| 6. Oversight | Audit, publication, dashboards, rating pack, bonds and escrow | F26–F30 | Built |

Decisions: books are kept in PUROJAS (an export for another system can be added later); a sample chart, clearly marked, until the official one is loaded; module money arrives as one summary voucher per module, day and type.

## Rules the books keep

- Every voucher balances. Account and function are required on every line; fund per voucher; ward optional.
- A posted voucher is never edited or deleted; a mistake is reversed by a second voucher that also needs approval.
- Whoever prepares a voucher cannot approve it, including an administrator. `approval.limits` (setting) caps what each role may approve.
- Voucher numbers are given at posting, per kind, fund and year, so posted numbers have no gaps.
- Months close in order, only after they end; a closed month takes nothing.
- The opening balances voucher is dated 1 April and reads as the year's opening in the ledger and trial balance.

## Rules for money in

- A module's money posts only while its link to Finance (I-09) is on, and from the city's posting start date. Earlier records come in with the opening balances. The date cannot change once anything has posted.
- One voucher per module, day and kind (billing, collection, concession, refund, deposit, transfer). Each module record posts once; running the posting again adds nothing. It runs every night at 00:30 city time and on demand.
- A module record that arrives after its month has closed posts today, with its own date in the narration.
- A kind of money with no account goes to suspense and stays listed until an account is chosen and it is moved out. Nothing is dropped.
- The control check compares, account by account, what the modules hold with what the books hold. The only allowed difference is what is waiting to be posted. So accounts that carry module balances are filled by postings alone: a deposit recorded in Finance cannot use one.
- Counted day closings are taken to the bank as a deposit. Whoever prepares it cannot confirm the bank credit. Confirming posts the voucher and marks each receipt "money reached the bank". A cheque that bounces afterwards is taken back out of the bank and loses that mark.
- Online money moves from the gateway account to the bank by a settlement voucher that needs approval.
- Water's connection deposits are read from the Water ledger. Earnest money, security and retention deposits are kept in Finance; receiving, refunding and forfeiting each need an approved voucher.
- Module vouchers cannot be edited or reversed in Finance; the correction is made in the module and posts across.

## Rules for money out

- One payee record per PAN, shared by every kind of bill. A payee is used only after someone other than the person who entered the details has verified them; any change sends it back to be verified.
- The budget goes from estimates to the Standing Committee and the Council (their resolutions are recorded; whoever prepared the estimates cannot record them). A revision starts from the figures in force and replaces them when approved.
- Free budget on a line is the estimate, plus or minus approved re-appropriations, less spent, set aside on open orders, and waiting on bills. Orders and bills beyond it are refused, or allowed by the commissioner with a reason (a setting).
- Works and supply bills are paid against an order, which set the budget aside; supply bills also need the goods received note.
- Deductions and advance recoveries are worked out from the rules; a changed figure needs a reason. The pre-audit points for the kind of bill are all confirmed before it is passed, never by the person who entered it, and within the approval limit.
- Passing a bill posts one journal voucher (expense, deductions, advance recovered, amount owed) and holds retention money as a deposit. A passed bill is undone by reversing that voucher, which is refused once anything from it is paid, remitted or released.
- A payment order is paid from one bank account of one fund, cannot exceed what is free in it, and is approved by someone other than the preparer. The books move only when the bank's result is recorded, only for what was paid; what failed waits again.
- Tax and cess deducted are remitted through payment orders; module refunds the books owe are paid the same way.
- An advance is approved by a second person, paid through a payment order and comes back from the payee's bills or as money received. An imprest stays outstanding and is topped up by recoupment bills.

## Rules for banking and closing

- Statements of a bank account follow each other without a gap, each opening with what the last closed with, and are saved only if the opening balance and the lines give the closing balance. Only the latest can be removed, and not once a reconciliation rests on it.
- Lines match by themselves only when there is no doubt: the same reference adding to the same amount, or one amount within `banking.matchDays` (3) with a single partner on each side. By hand, both sides must be equal. Entries on one side alone match only if they cancel out, or cleared before the first statement loaded.
- Something only the bank knew (charges, interest, a direct credit) is entered from the line as a voucher for approval, and answers to the line once posted. Accounts that hold module balances cannot be used.
- A reconciliation as at a date is prepared when nothing is unexplained, approved by someone else, and refused if the books or matches changed in between. What it covers cannot then be unmatched.
- A month cannot be closed with vouchers waiting for approval; a missing reconciliation blocks it only if the city's rule says so. Unfinished vouchers, unposted module money, suspense and unpassed bills are warned about.
- An accrual or prepayment is dated in a month that has ended, uses no cash, bank or module account, and when approved its reversal posts on the first day of the next month.
- A bill dated in a year, received by the cut-off (30 April by default) and not in that year's books gets a provision dated 31 March, reversed on 1 April.
- The last month of a year is closed only by the year-end close: asked for by the accounts officer, approved by the commissioner. It moves each fund's income and expenditure into the municipal fund balance with closing vouchers, closes March and carries open orders into the next year. Balances carry forward by themselves, so opening balances are loaded only for the first year in the books.
- Reopening a year (commissioner, with a reason) reverses the closing vouchers, opens March and brings the orders back.
- The statements come from posted vouchers, by fund or all together, beside the year before, with accounts under their major group and notes per year. Which groups count as investing, financing or non-cash in the cash flow is a setting. A year not yet closed is marked provisional.

## Rules for statutory work and assets

- A figure that depends on a voucher counts only while that voucher is posted and not reversed. Registers propose vouchers; a second person approves them as any other.
- Grant money released is held as unspent until posted spending of the grant's fund is charged to it, once only. Used money becomes income (revenue grants) or capital contribution (capital grants). Utilisation certificates take their figures from the books and are approved by someone other than the preparer.
- A payroll run is loaded as a file, checked against the budget (beyond it only with a reason, by the city's budget rule) and passed by someone other than the loader. Passing posts salaries and deductions; net pay, employee by employee, and deductions to be paid over then wait in Payments.
- An asset comes onto the register from the opening balances or from posted spending, each entry used once. Depreciation is straight line, month by month, by class. Improvements, revaluations and disposals each post a voucher. The register is checked against the ledger account by account.
- A loan carries its repayment schedule; instalments appear in Payments a month before they fall due. Investment receipts and interest accruals post vouchers; an accrual is reversed on the first day of the next month.
- Stores movements arrive as a file, in date order, and are valued at weighted average. Receipts reach the books through the supplier's bill; issues and count differences by a journal for approval.
- Tax invoices post to their own receivable and tax accounts. Input credit is claimed from passed bills, once, and checked against the supplier statement. A return is recorded as filed only for an ended month whose invoices are all posted and agree with the ledger; unused credit is carried to later returns, and what is payable waits in Payments. GST deducted from suppliers is certified once all of it is remitted.

## Rules for oversight

- An audit query is internal (raised by internal audit) or a statutory or CAG objection (recorded with its para number), tied to vouchers, answered by the accounts section or the department it is addressed to, and closed by audit; whoever answered never closes it. A department sees only what is addressed to it.
- Internal audit draws a sample of a period's posted vouchers: all at or above an amount, and a random draw from the rest that its recorded seed repeats. Nobody checks a voucher they prepared; a voucher found wanting raises a query.
- Accounts are published only for a year that has ended; audited accounts only for a closed year, with the auditor, opinion and date. The statements are kept as they stood, someone other than the preparer publishes them, and published ones are open at `/public/accounts?tenant=<city>` without signing in. Years before the books began are recorded with where they are published.
- The Finance Commission checklist reads publication, national submission and property tax collection growth from the registers and the Property Tax ledger; other conditions are confirmed by hand with evidence. The conditions are a setting.
- The Financial Health Index scores each indicator between a floor and a target and takes the weighted average of those with data. Indicators, weights and limits are a setting; a snapshot is kept each night. The Citizen Happiness Index waits for Module 3.
- The rating pack is read from the books, registers and modules; each rating exercise keeps the pack as it was sent, with the agency's queries and the rating.
- A bond is issued only after the Council and State approvals are recorded. Posted spending shown as paid from it is counted once and cannot then be reversed. Each bond's escrow, interest, sinking fund and reserve accounts are its own. A pass of the escrow brings in the pledged collections since the pass before, fills the interest account, the sinking fund and the reserve in that order, and releases the rest, by one contra voucher for approval. Interest and redemption appear in Payments a month before they fall due.

## Where things are

- API: `backend/services/core_service/app/api/v1/fin/` (`masters`, `vouchers`, `books`; money in: `sources` reads the modules, `posting`, `banking`, `deposits`, `nightly`; money out: `vendors`, `budget`, `bills`, `payments`, `advances`; banking and closing: `reconciliation`, `closing`, `statements`; statutory and assets: `grants`, `payroll`, `assets`, `treasury`, `stock`, `gst`, sharing `links`; oversight: `audit`, `publication` (with the public endpoints), `rating`, `bonds`, `insights`), pure rules in `app/core/fin_calc.py`, tables in `app/db/fin_models.py`.
- A new module joins by adding its reader to `MODULES` in `sources.py` and its account mapping to the state pack.
- Seed: `app/db/fin_seed.py` and `app/db/state_packs/sample_chart.json` (development only, except the 30 module components).
- Console: `frontend/urban-console/src/app/modules/finance/` (Books, Money in, Money out, Banking and closing, Assets and statutory, Oversight, Setup). The phase 5 screens share `sections/fin-register-screen.ts`, `fin-table` and the form, record and pick panels under `dialogs/`.
- A register that has something to pay adds its list to `WAITING` and `STILL_PAYABLE` in `payments.py`.
- Settings added: `payroll.setup`, `assets.setup`, `treasury.setup`, `stock.setup`, `gst.setup`; phase 6: `oversight.setup` (account groups), `oversight.health`, `oversight.fcConditions`, `oversight.gsdpGrowth`, `oversight.bondIncentive`.
- The public accounts page is `frontend/urban-console/src/app/modules/public-accounts/`.
- Roles: `accountant`, `accounts_officer`, `internal_auditor`, `commissioner`, `cashier`, and `department_officer` (sends the department's own bills); permissions appear in the Roles & Permission Matrix.

## Test

```
cd backend/services/core_service
python -m pytest tests/fin -q
```

## Still needed

- From the city: official chart of accounts and statement formats, audited opening trial balance, approval limits, bank accounts, the date module money should post from.
- Bank deposits are still confirmed by hand; the bank statement then matches them. Statements arrive as a CSV file: there is no direct bank feed (E-04).
- Statement layouts and notes follow the sample chart; the state manual's own formats and schedules are needed, as are its rules for the cut-off, provisions and cash flow classification.
- Not built: accounting units with their own books and the elimination of dealings between them (wards are a tag on voucher lines), an export of statements in the state's own layout, and e-signing of reconciliations or accounts.
- Deduction rates, thresholds and pre-audit points in the sample pack: confirm with the tax adviser and current government orders.
- Stand-ins: PAN, GSTIN and bank details are checked for shape and verified by a person, not against government or bank services; payment orders download as a file (no digital signature, bank, treasury or PFMS connection); the deductions export gives the figures for returns and certificates but files and prints nothing.
- Not yet built: departments entering their own estimates (the accounts section enters or loads them), payment advice sent to payees, the paid status shown back on Property Tax and Water refunds, and matching supply bills to stores records (Module INV).
- Stand-ins in phase 5: Payroll (Module 8) and Stores (Module 17) are not built, so pay runs and stock movements arrive as CSV files or API calls; the link to municipal property and the map (Module 15, GIS) is a typed reference.
- No connection to the GST network or e-invoice portal: returns are exported or typed there, and the IRN and acknowledgement numbers are entered afterwards. The deduction certificate produced is not the portal's GSTR-7A.
- Not built in phase 5: GST credit notes (an invoice in a filed return cannot be corrected), salary income tax returns, and the state's own utilisation certificate format.
- To confirm for phase 5: payroll deduction codes and payees, asset classes and useful lives, GST treatment, rates and SAC codes per service.
- Stand-ins in phase 6: no connection to the national accounts platform (cityfinance), a rating agency, an exchange, depository or trustee; files download and acknowledgements, filings and ratings are entered by hand. Documents are not attached to queries or filings (Module 9 is not built).
- Not built in phase 6: audit plans and programmes beyond sampling, bond buy-back or early redemption, and automatic scheduling of the escrow (a person runs each pass).
- To confirm for phase 6: Finance Commission conditions for the grant year, health indicator limits and weights, bond incentive rates and caps, and the escrow order in each trust deed.
- Database migrations before real books go live (the repository has none).
- Menu and page titles are in English and Telugu; the text inside Finance screens is English only.
