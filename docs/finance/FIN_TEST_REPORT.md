# FR-FIN verification report

Run dates and results must reflect commands actually executed in the current workspace. Do not interpret this file as acceptance of requirements whose workflows are not implemented.

## Verified 2026-12-17

- Backend Finance suite: `python -m pytest apps/finance/tests.py -q` — **13 passed** in 242.23 seconds. It ran against the isolated test database after stopping the local ASGI server to free PostgreSQL connections.
- Frontend focused suite: `npm.cmd test -- --run src/features/payments/FinanceJournalPanel.test.tsx src/features/payments/FinanceWorkspace.test.tsx` — **9 passed**.
- Production frontend build passed with 1706 modules. Vite reports the existing large-chunk warning (largest bundle about 1.46 MB).
- Targeted Ruff, Prettier, Django system check, migration drift check and `git diff --check` passed. Migration history check warns only when using the default DB without credentials; the model/migration state reported no changes.
- Applied `finance.0004_journalentry_reversal` and `finance.0005_financevoucher` to the explicitly isolated loopback demo DB; the idempotent seed completed and created three synthetic vouchers.
- Headless Chrome login through existing IAM succeeded. Finance workspace loaded, the three seeded vouchers appeared, a synthetic ₹17.50 receipt voucher was created and posted, then appeared as posted after a new login. The P&L screen loaded. The browser run observed no Finance API 4xx responses.
- Workspace notifications still log a WebSocket connection warning when local Redis is not running; Finance REST endpoints work without Redis.

## Coverage still missing

Full browser coverage of account changes, reversal, and all reports; cross-module integration tests; permission-denial matrix; concurrency tests; voucher PDF/attachments; invoice allocations; AR/AP, expenses, petty cash, cost centres, bank reconciliation, tax, cash flow, exports and full close/adjustment checklist are not covered or implemented. The backend suite does not yet include a browser-level or configured Procurement AP-consumer test.
