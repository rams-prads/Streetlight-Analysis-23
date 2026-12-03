# Module 4: Finance & Accounting (FIN)

The single general ledger of the city. Requirements: SRS v2 section 16 (processes FIN-F01 to F30, requirements FIN-FR-001 to 030), Technical Architecture v2 section 18.4. UI rules: [PUROJAS_DESIGN_SYSTEM.md](PUROJAS_DESIGN_SYSTEM.md).

## Build phases

| Phase | Scope | Processes | State |
|---|---|---|---|
| 1. Books | Chart of accounts, funds, functions, years and months, maker-checker vouchers, opening balances, ledger, cash and bank book, trial balance | F01, F02 (funds) | Built |
| 2. Money in | Daily summary vouchers from Property Tax and Water, exceptions, bank deposits (adds day-close-to-bank to Water), receipt realisation, deposit register, bank accounts | F07–F10 | Built |
| 3. Money out | Vendors, budget and budget control, bills with deductions, two-person payments, advances and imprest | F03–F05, F11–F14 | Next |
| 4. Banking and closing | Bank statements and reconciliation, month and year close, financial statements | F22–F25 | |
| 5. Statutory and assets | Grants, payroll posting, fixed assets, borrowings, stock value, GST and GST TDS | F06, F15–F21 | |
| 6. Oversight | Audit, publication, dashboards, rating pack, bonds and escrow | F26–F30 | |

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

## Where things are

- API: `backend/services/core_service/app/api/v1/fin/` (`masters`, `vouchers`, `books`; money in: `sources` reads the modules, `posting`, `banking`, `deposits`, `nightly`), pure rules in `app/core/fin_calc.py`, tables in `app/db/fin_models.py`.
- A new module joins by adding its reader to `MODULES` in `sources.py` and its account mapping to the state pack.
- Seed: `app/db/fin_seed.py` and `app/db/state_packs/sample_chart.json` (development only, except the 30 module components).
- Console: `frontend/urban-console/src/app/modules/finance/` (Books, Money in, Setup).
- Roles: `accountant`, `accounts_officer`, `internal_auditor`, `commissioner`, `cashier`; permissions appear in the Roles & Permission Matrix.

## Test

```
cd backend/services/core_service
python -m pytest tests/fin -q
```

## Still needed

- From the city: official chart of accounts and statement formats, audited opening trial balance, approval limits, bank accounts, the date module money should post from.
- Bank deposits are confirmed by hand; matching against bank statements comes with phase 4.
- Database migrations before real books go live (the repository has none).
- Menu and page titles are in English and Telugu; the text inside Finance screens is English only.
