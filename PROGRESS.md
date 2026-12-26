# Progress — private beta 0.1

Implemented: tenant-scoped data model, PBKDF2 authentication and hashed sessions, ledger in integer minor units, account transfers, corrections, transaction edit/soft-delete, wallet reconciliation, expense and income reports, budgets, goals, lending/borrowing, recurring schedules, XLSX/CSV exports and personal JSON backup/restore. Responsive dashboard with three themes. Telegram message parser, private single-use linking, idempotent message updates, undo, balance, summaries, and due notifications.

Verified locally: 9 unittest cases passing, including HTTP auth + cross-tenant isolation, CSRF origin check, transfer totals, integer precision, reconciliation, recurring payments, mock Telegram linking and duplicate handling, XLSX ZIP structure, personal backup restore. JavaScript syntax check passed. Browser interaction/mobile UI, live Telegram delivery, production hosting and public security audit remain unverified. Public registration closed by default. No real tokens, passwords or records included.


## Production publish (2026-12-26)
Storage layer split (`store.py`): SQLite local/tests, Supabase Postgres via PostgREST in production (`pocketledger_*` tables, RLS on, service-role only). Vercel Python function + domain pocketledger.zerostudio.tech, one-time owner setup link, change-password in Settings, Telegram webhook endpoint (bot token still to be configured), `/health` queries DB for uptime pings. Local unittest suite still 9/9 on SQLite.

Production deploy triggered 2026-12-26 (Vercel git-linked, Supabase backend).
Owner setup link rotated after live E2E test; test account deleted.

## Public Telegram beta release candidate
- Existing owner accounts, ledger records and established bot bindings preserved; two-step one-time confirmation for every new Telegram connection.
- Owner-only bootstrap, rate limits stored in the database (including serverless requests), private recovery code, session revocation, account deletion, private-chat sender validation, duplicate undo protection, and complete paginated reads.
- Live config check: signup closed, bot username empty, health database Supabase. No private data read, live Telegram token or hosting mutation.
- Local verification: 15 Python tests; Chromium two-account browser test; actual isolated PostgreSQL-engine migration/RPC smoke; JS syntax. Real Supabase deployment, actual bot webhook/delivery, account privacy and wider traffic review are next. Apply migration 202612260002 and configure hosting before enabling PUBLIC_SIGNUP. See PUBLIC_BETA.md.
