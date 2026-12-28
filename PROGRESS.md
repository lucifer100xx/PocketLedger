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

## Telegram Loans & dues — 2026-12-27
- Four Telegram loan commands (lend, collect, borrow, repay), Bangla digits, precise wallet matching, private ten-minute confirm/cancel codes, immutable duplicate request refs, atomic PostgreSQL confirmation, and settlement/undo safeguards. No actual transfers.
- All-time person history with pagination, separate receivables/payables, FIFO partial/full settlement, optional due dates and overdue tracking; authenticated web loan totals, date form, exports and auto-refresh. Optional private reminders in the existing opt-in local daily worker; on-demand /due in webhook mode, no automatic Vercel scheduler.
- Additive migration 202612270003 preserves existing data and bindings; SQL grants restrict new tables/RPCs to service role. Ordinary undated record writes remain compatible before migration; new confirmations/due dates require the migration.
- Verified 25/25 Python tests (SQLite, HTTP/authenticated two-account mock Telegram webhook, concurrent retries, undo, old-schema guard), both actual isolated PGlite PostgreSQL migration/RPC scripts, Python/JavaScript syntax, and Chromium browser at 320/393/1440px with two independent accounts, live loan sync and due-date form. No production database mutation, actual bot message, native-device or live Supabase deployment test.

## V3 Phase 1 — guided Telegram core (2026-12-27)
- Private inline dashboard, durable tenant-scoped wizard state and version-bound callback buttons. Income, expense, own-wallet transfers and all four loan types have guided amount/category/person/wallet/note/due forms as applicable. Confirmation writes once to shared ledger; repeated/stale buttons, cross-account wallets and unlink are guarded. Loan settlement rechecks outstanding, rejects and consumes an over-limit preview.
- Smart explicit Bangla/Banglish/English keyword inputs, category clarification on ambiguity, short loan aliases, legacy command compatibility; account/loan/budget/goal/recurring status, history search, today/7-day/month reports and authenticated website settings link.
- Additive migration 004, atomic Supabase confirmation RPC, callback-aware webhook setup. No production DB/deploy/bot messages. Native receipt uploads, advanced Telegram management, private CSV attachment export and automatic scheduled reminders remain later phases.

## V3 Phase 2 — transaction management milestone
- Private Telegram history and search details, confirmed field edits, deletion and latest-entry undo. Version/snapshot validation guards stale web edits, retries, foreign entries, and loan settlement dependencies.
- Confirmed month/all CSV export to a linked private chat only, in-memory bounded export with formula-safe text and duplicate claim protection; old explicit command behavior retained.
- Additive migration 005 and isolated management tests (SQLite, mocked Telegram webhook and PGlite); no production deployment, data reset, real bot messages or signup change. Advanced guided wallet/budget/goal/recurring writes, receipt media and schedules remain pending.

## V3 planning milestone
- Private guided Telegram wallet creation/metadata edit, daily and monthly category budgets, savings goals with saved amount and optional due date, confirmed budget/goal removal.
- Atomic migration 006 planning RPC with own-record snapshots, duplicate prevention, stale-preview guards and service-role isolation. No production reset, deploy, real Telegram messages or public signup changes.
- Recurring write flows and scheduling, private receipt attachments remain pending.

## V3 recurring and schedules milestone
- Guided create/edit/pause/resume/delete of recurring expense/income templates with scoped snapshot-confirmation; templates do not automatically record ledger entries.
- Opt-in due/budget/daily/weekly summary preferences, configurable 08–21 Dhaka send hour, quiet hours, private aggregate messages, unlink reset, bounded rotating scan, atomic at-most-once reservation. Added explicit trusted external runner; existing global daily-summary switch does not opt users in. No public endpoint.
- Additive migration 007, mock private scheduler and webhook tests, isolated PostgreSQL tests. No live deployment, bot notification, credentials or signup change. Receipt attachments/privacy controls remain subsequent work.

### V3 Phase 5 — receipt and auth refresh
- Private receipt upload/download/removal and own ZIP, validated bounded data and metadata-free JPEG, owner-scoped storage and deletion; no public links. Migration 008 is additive.
- Confirmed 53/53 Python regression checks, PostgreSQL migration 008 create/reapply and scope/retention/duplicate guards, actual two-account HTTP receipt checks, Chromium slow session refresh and transient retry in 393px and 1440px viewports.
- Production migration/deployment and actual bot receipts remain owner verification; no public signup/scheduler activation.

### V3 Phase 6 — natural language and Bengali bot mode
- Deterministic flexible loan/expense/income/transfer text recognition (Bangla numerals, spelling variants, variable word order, existing account wallet aliases), missing fields guided, explicit preview and confirmation, old syntax preserved. Per-account locale choice via Settings or /language; migration 009 additive. No cloud AI dependency.
- Existing data and transaction semantics retained; no live sends or deployment.
- Verified 62 Python regression tests, including actual locale/natural-language webhook to web state, two-user isolation, stale/retry and transfer; PostgreSQL 009 fresh/reapply/role-scope checks passed. Production migrations and deployment remain owner action.

### V3.0.1 — Banglish loan vocabulary hotfix
- Reproduced rejection of `Loan dilam 2000 rohan ke cash` and `Loan dilam 2000 rohan cash`. Added explicit loan/লোন give/borrow aliases and localized help; bare ambiguous loan requests are not guessed.
- Both exact commands now open a confirmation preview for the correct person, amount and wallet. Regression suite: 63/63; focused HTTP webhook (mock Telegram delivery) passes in Bengali mode, including cross-account denial, duplicate confirmation and web-ledger sync. No new migration; redeploy main after applying any previously missing migrations. No live data or messages changed.

### V4 — Illustrated Everyday and Bangla Pocketbook
- User selected 06 Illustrated Everyday and 03 Bangla Pocketbook. Both are available from the dashboard's theme selector and Settings, with authenticated profile persistence across refresh and devices. Legacy sage/dark/navy stored values render Illustrated Everyday until the user chooses one of the two designs; older clients can still submit those legacy theme keys. No database migration is needed.
- Original self-hosted SVG artwork: warm cream/coral/petrol-teal everyday Dhaka illustration (student, books, bus, plants, bridge); terracotta paper/leather pocketbook, rickshaw and architectural line art. Locally served assets, no remote font/image requests or trackers. Responsive dashboard with real wallet, receivables/payables, income/expense, savings, category and budget data; compact mobile recent entries, accessible controls and reduced motion. All existing ledger/bot functionality remains.
- Theme-only settings write is authenticated, validates allowlisted values and avoids changing the selected default wallet. Existing settings save remains supported. Cross-account wallet misuse denied; no production data changed.
- QA: 66 Python regression tests, real Chromium two-theme navigation at 320/393/768/1440 widths, browser persistence across reload/device and two-account isolation, actual local artwork, settings save and add-entry dialog. Existing auth refresh and two-account Telegram pairing/loan/transaction/web sync browser regressions pass on the final source. Initial QA exposed header navigation selector catching form clicks, fixed by using a separate view attribute; narrow Settings input overflow and recent-list clipping corrected. No deployment, migrations or real Telegram messages performed.

## Installable PWA — 28 Dec 2026
- Manifest (standalone, root scope/start URL, stable app identity, 192/512 PNG and maskable icon, Apple touch icon), root-scoped service worker, install controls on login, Settings and dashboard footer. Android/iOS/desktop fallback instructions.
- Finance privacy: network-only root; no Cache Storage or private API interception; no caching of receipts, sessions, exports, or setup links. A generic offline page only; no database migration or changes to Telegram auth.
- Verification: existing 76 Python tests and 2 PWA HTTP tests passed, Node service worker privacy tests passed. Actual mobile-emulated Chromium: manifest no errors, Page.getInstallabilityErrors returned empty; real service worker controls page, synthetic install prompt and fallback dialog, real local login/settings, offline generic 503 page and reconnect/session, Cache Storage empty throughout. Native OS install itself not exercised. Browser regression: CHROMIUM_EXECUTABLE=/path/to/chromium python tests/browser-pwa.py (requires Playwright).
