# Module 4: Finance & Accounting (FIN)

The single general ledger of the city. Requirements: SRS v2 section 16 (processes FIN-F01 to F30, requirements FIN-FR-001 to 030), Technical Architecture v2 section 18.4. UI rules: [PUROJAS_DESIGN_SYSTEM.md](PUROJAS_DESIGN_SYSTEM.md).

## Build phases

| Phase | Scope | Processes | State |
|---|---|---|---|
| 1. Books | Chart of accounts, funds, functions, years and months, maker-checker vouchers, opening balances, ledger, cash and bank book, trial balance | F01, F02 (funds) | Built |
| 2. Money in | Daily summary vouchers from Property Tax and Water, exceptions, bank deposits (adds day-close-to-bank to Water), receipt realisation, deposit register, bank accounts | F07–F10 | Next |
| 3. Money out | Vendors, budget and budget control, bills with deductions, two-person payments, advances and imprest | F03–F05, F11–F14 | |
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

## Where things are

- API: `backend/services/core_service/app/api/v1/fin/` (`masters`, `vouchers`, `books`), pure rules in `app/core/fin_calc.py`, tables in `app/db/fin_models.py`.
- Seed: `app/db/fin_seed.py` and `app/db/state_packs/sample_chart.json` (development only, except the 30 module components).
- Console: `frontend/urban-console/src/app/modules/finance/`.
- Roles: `accountant`, `accounts_officer`, `internal_auditor`, `commissioner`, `cashier`; permissions appear in the Roles & Permission Matrix.

## Test

```
cd backend/services/core_service
python -m pytest tests/fin -q
```

## Still needed

- From the city: official chart of accounts and statement formats, audited opening trial balance, approval limits, bank accounts.
- Database migrations before real books go live (the repository has none).
- Menu and page titles are in English and Telugu; the text inside Finance screens is English only.
