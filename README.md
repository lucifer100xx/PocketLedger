# PocketLedger — Personal Finance Manager

A Telegram-first, responsive BDT expense manager with Sage Light, Emerald Dark and Navy Banking themes. One shared ledger powers the web app and Telegram bot: SQLite locally, Supabase Postgres in production (see `store.py` and `supabase/migrations/`). Accounts are isolated by user ID and database foreign keys. Registration is closed by default. Production first uses a one-time owner setup link (`/setup?token=...`, single account, expiring); then public multi-user signup can be enabled after the additive pairing migration, owner setup and bot checks. This release candidate is a controlled public beta, not a completed independent security audit.

## Quick start (local, no external dependencies)

Python 3.11+ (Linux/macOS/Windows with IANA timezone data; Bangladesh fallback is UTC+06:00). Run in the repository directory:

```
python server.py create-user
python server.py
```

Choose your own username and strong password at the private terminal prompts. Open **http://localhost:8080** and sign in. Default wallets: Cash, Bank, bKash, Nagad, Rocket, all starting at zero. Use Wallets → Reconcile to set an existing actual balance without counting it as income. Use Add entry for new transactions. No sample transactions, credentials, or personal data are created.

### Telegram connection

1. Create a bot in Telegram with BotFather, keeping the token private.
2. Set `TELEGRAM_BOT_TOKEN` in the bot process environment and `TELEGRAM_BOT_USERNAME` (without @) in the web server process. Both processes must use the same absolute `LEDGER_DB` path or be started from the same project directory.
3. Start `python bot.py` in a second terminal. Sign in to the website, choose Telegram bot → Generate secure link → Open Telegram. If the username is not configured, manually send the displayed /link command to the bot.
4. A link is single-use and expires in ten minutes. The bot first returns a separate confirmation code; enter it in your signed-in website → Telegram bot → Confirm connection. No finances are accessible before this second step. Only private chats from the linked Telegram user are accepted. Revoke future access via Unlink on the website.

Examples:
- `+500 from baba` (family income in default wallet)
- `-100 food bkash` (food expense from bKash)
- `-৫০ riksha` (Bangla digits / Banglish transport)
- `transfer 500 cash to nagad` (own-account transfer, not spending)
- `lend 1000 to Rahim bkash` (money you lent)
- `collect 300 from Rahim cash` (money returned to you)
- `borrow 500 from Karim cash` (money you borrowed)
- `repay 200 to Karim bkash` (money you returned)
- `/loans`, `/loan Rahim` (all-time balances and history), `/due`
- `/balance`, `/today`, `/month`, `/wallets`, `/undo`, `/help`

**Loans:** each loan command first shows a private ledger preview; copy its `/confirmloan CODE` or `/cancelloan CODE` within 10 minutes. Wallet balances and web records change only when confirmed. Replayed commands/confirmations do not create duplicate entries. Amounts support Bangla digits (e.g. `lend ১০০০ to Rahim bkash`). Wallet defaults to your selected wallet if omitted; use `via Personal bKash` for a precise multi-word wallet and quotes around a person if their name ends with a wallet name (e.g. `borrow 500 from "Rahim Cash" via Bank`). Add `due YYYY-MM-DD` after a lending or borrowing entry; repayments do not have their own due date. Case/spacing-insensitive exact person matching and oldest-principal-first settlement calculate partial, settled and overdue balances. Telegram rejects a collection/repayment exceeding that direction's outstanding total; existing legacy negative dues remain visible as Needs review. Use `/loans page 2` and `/loan Rahim page 2` for longer histories. `/undo` reverses your last eligible Telegram entry; a principal with a dependent settlement must be corrected through the website first.

/due shows today's and overdue loan obligations as well as recurring items. /loanreminders on opts into aggregate loan counts when the user also enables Due reminders under Settings and the operator enables the scheduler. off disables scheduled loan counts. It never contacts debtors. Manual /due works anytime. Loan entries are bookkeeping only, not actual payments.

Unrecognized descriptions go into Other; users can edit them on the website. Parsing uses rules, not an AI API. Income descriptions can become source labels. Amounts use integer poisha. Wallet balances can become negative to faithfully represent ledger corrections; reconcile to actual balances. Loans and transfer entries affect balances but aren't ordinary income/expenses. A savings goal is an earmark, not an actual wallet transfer. Recurring due items are only recorded when confirmed; scheduled summaries and due reminders are opt-in and disabled by default; see V3 reminder settings and scheduler. The bot reports budget limits at 80%+ on user-initiated expenses. It uses long polling; do not run multiple workers for one bot.

## Website
- Overview with current balances and selected month metrics, cashflow graph, spending breakdown
- Accounts: editable cash/bank/MFS/custom wallets, reconciliation
- Transactions: monthly filtering, search, edit, soft delete
- Budgets: category-specific or total, daily/monthly
- Goals, loans/dues, calendar, recurring income/bills
- Income sources, CSV and XLSX exports, browser Print → Save PDF
- Personal JSON backup export; local-only restore to an unused account. Online restore is paused pending transactional implementation.
- Three themes, responsive mobile navigation, private sign-in and Telegram linking
- Visible Overview, Loans & dues, and Transactions refresh every 15 seconds while idle (not during editing); opening Loans or Transactions refreshes immediately, and Loans also provides a Refresh button. Loan due dates are included in exports and personal backups.

## Install as an app (PWA)

Open PocketLedger using HTTPS in Chrome/Edge or Safari. Choose **Install PocketLedger** on sign-in or at the dashboard footer, or use the browser's install/Add to Home Screen option. On iPhone/iPad: Safari → Share → Add to Home Screen. In the Telegram webview, open the site in your regular browser first. The installed app opens standalone and retains the normal authenticated experience. An internet connection is required; the service worker never caches financial information, API responses, receipts, or credentials. No database migration or new environment variables are needed.

## Configuration
Set these as environment variables (not command arguments for secrets; do not commit .env):
| variable | default / purpose |
| --- | --- |
| LEDGER_DB | data/pocketledger.sqlite (local only) |
| SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY | production database (both set = Supabase backend) |
| POCKETLEDGER_SETUP_TOKEN_HASH / _EXPIRES | one-time owner setup link |
| TELEGRAM_WEBHOOK_SECRET | production Telegram webhook secret |
| HOST | 127.0.0.1 |
| PORT | 8080 |
| PUBLIC_ORIGIN | http://localhost:8080 (exact browser origin, no trailing slash) |
| COOKIE_SECURE | 0 for loopback HTTP; 1 for HTTPS |
| PUBLIC_SIGNUP | 0. Set to 1 only after the migration, owner setup, sender/Telegram config and two-account QA. |
| TELEGRAM_BOT_USERNAME | empty; bot name for the deep link |
| TELEGRAM_BOT_TOKEN | required for worker only |

Production deployment: Vercel Python function (`api/index.py`, all routes rewritten to it) + Supabase Postgres. For a fresh database apply `supabase/migrations/202612260001_pocketledger.sql`, `202612260002_public_pairing.sql`, then `202612270003_telegram_loans.sql` in order. An existing paired install should apply **only the new `202612270003_telegram_loans.sql` migration**. Back up first; run the new migration before testing the updated bot or deploying this revision. If Git-linked Vercel deploys code before migration, ordinary ledger entries remain compatible; new Telegram loan confirmations and due dates ask the operator to apply the missing migration. Do not reset the production database or Telegram binding. Then retain/set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `PUBLIC_ORIGIN=https://pocketledger.zerostudio.tech`, `COOKIE_SECURE=1`, `PUBLIC_SIGNUP=0`, `POCKETLEDGER_SETUP_TOKEN_HASH` (sha256 hex of a one-time token) and `POCKETLEDGER_SETUP_EXPIRES` (unix time) in the hosting environment. Tables are `pocketledger_*` with RLS enabled and no anon policies; only the server's service-role key can reach them. `/health` queries the database, so an uptime ping keeps the free Supabase project awake. Telegram in production uses the webhook (`POST /api/telegram/webhook`, `TELEGRAM_BOT_TOKEN` + `TELEGRAM_WEBHOOK_SECRET` env, set the webhook with Telegram's setWebhook and the same secret); locally `python bot.py` long-polls instead. Personal backup files contain sensitive financial information; store them securely.

## Test
```
python -m unittest discover -s tests -v
node --check web/app.js
```
Optional isolated PostgreSQL checks: `node tests/postgres-smoke.mjs` and `node tests/postgres-loans.mjs` (install PGlite in a disposable tools directory). Browser QA: `node tests/browser-smoke.mjs` with Playwright + Chromium. See PUBLIC_BETA.md for module environment variables. Tests use disposable DBs and mock Telegram updates; no live bot token, bank connection, or real payment. See PROGRESS.md.

## Public beta: one bot, independent user profiles

See [PUBLIC_BETA.md](PUBLIC_BETA.md). Users register with their own username (not email) and a 12+ character password, save a private recovery code, and pair their Telegram in two steps. Existing confirmed Telegram bindings and ledgers are preserved. Data isolation is enforced in the server and with tenant-scoped foreign keys; public access to Supabase tables and pairing RPCs is not allowed. Password reset revokes sessions and unlinks Telegram. Account deletion removes active ledger records and sessions but cannot erase historic Telegram chat messages or operator backups.

Production: keep public signup closed until the new migration is applied and owner account and real Telegram webhook are tested. Use a staging deployment for two-account isolation and live mail-free recovery; production is not independently pentested and no absolute security is promised. No bank/MFS API integration. Never enter bank credentials, PINs, OTPs or card numbers. Telegram bot messages are not end-to-end encrypted.

## V3 Phase 1 — guided Telegram dashboard
After linking your private Telegram chat, tap `/menu` or `/start`. The buttons open Income, Expense, Transfer, Loans, Wallets, History/Search, Reports (today/7 days/month), Budgets, Goals, Recurring, Due and Settings. The guided entry forms ask for the amount, category/person, wallet, optional note or receipt reference and loan due date when applicable. Confirm or cancel on the final screen; no balance changes during the draft. Drafts expire after 15 minutes, stale buttons cannot submit, and unlinking revokes drafts. Menu/navigation does not move money. Use `/cancel` to abandon a form. Existing explicit +/- and transfer commands keep their old immediate-record behavior outside a form; existing loan confirmations also include inline buttons.

Smart forms accept explicit phrases such as `expense 100 food bKash`, `khoroch ১০০ খাবার`, `income 500 salary`, and short loan phrases such as `lend 1000 Rahim cash` or `dhar dilam 1000 Rahim`. A single recognized category may be preselected, but ambiguous/missing categories prompt you to choose. Bare amounts prompt a type choice. No AI API, external bank credentials, or receipt upload is required.

**Deployment gate:** an existing install applies only `supabase/migrations/202612270004_telegram_guided.sql` after 003; fresh installs apply 001→002→003→004. Redeploy newest main and run `python tools/configure_telegram.py --apply` with the existing verified webhook secret and bot credentials privately. This updates the Telegram webhook's allowed update types to both `message` and `callback_query` without dropping pending updates. Existing ordinary commands remain supported before migration; guided writes require 004. Do not run local polling alongside webhook mode. Test with two independent private test accounts before opening signup.

Phase 1 provides guided creation of all seven entry types, read-only account/budget/goal/recurring/report menus, own-history search, web balance sync and notes. Direct Telegram account/budget/goal/recurring management, history edit/delete confirmation, CSV attachment export, receipt image handling and configurable automatic serverless schedules were deferred from Phase 1; use the authenticated website for those existing controls. No debtor messages, public media uploads or actual transfers.

## V3 Phase 2 — private transaction management
History/Search now opens individual entries. Edit amount, note, category, wallet, person, date and applicable transfer destination/loan due date, or delete with an explicit preview and confirmation. Stale previews and changes that would worsen a loan's outstanding settlement are rejected. Use Menu → History → Undo latest Telegram entry for a preview; legacy `/undo` retains its prior behavior. Reports → Export CSV (or `/export`) offers a confirmed month/all-record export in the linked private chat. CSV text is guarded against spreadsheet formula injection. This is ledger bookkeeping only, not a payment or bank action. Telegram bot messages/files are not end-to-end encrypted; use the authenticated web export if more appropriate.

Existing guided installations apply `supabase/migrations/202612270005_telegram_management.sql` after 004; fresh installs apply 001→005. Redeploy newest main, preserve credentials and existing accounts, and keep signup disabled until staging checks with two independent users are complete. No database reset is needed. New management operations fail closed until 005 is applied. Run `node tests/postgres-management.mjs` with isolated PGlite and the Python test suite for offline verification. Guided wallet/budget/goal/recurring changes, receipt media and scheduled notifications remain future work.

## V3 planning — Telegram wallets, budgets and savings goals
From the private menu, use Wallets to add an account with its opening balance and edit name/type. Wallet deletion, balance reconciliation and destructive operations are not offered in Telegram. Existing transfer workflow remains unchanged. Budgets supports daily/monthly category limits, editing limits and confirmed deletion. Goals supports name, target, saved amount, optional due date, edits and confirmed deletion. Goal saved amounts are tracking fields, not transfers. All changes use explicit confirmation, private scoped records, duplicate and stale-preview guards; web state is updated from the same ledger.

Apply additive migration `supabase/migrations/202612270006_telegram_planning.sql` after 005 (fresh installs 001→006), then redeploy newest main. Existing records and bindings remain unchanged. Keep signup closed until independent staging verification. Recurring scheduling and receipt media remain pending.

## V3 recurring templates and opt-in scheduled reminders
In the private Telegram menu, Recurring creates income/expense templates with an amount, source account, category, due date and weekly/monthly/yearly interval. Edit any field, pause/resume, or delete after confirmation. The web dashboard shares the same templates. Saving or pausing a template **does not record a transaction or pay a bill**. The web dashboard's existing due-item recording remains the explicit action to record a payment/income.

Settings → Reminder preferences enables due reminders (aggregate recurring counts, plus loan counts when /loanreminders on is enabled), budget warnings (80%+ usage), daily summary and Sunday weekly summary. All are OFF by default and require explicit confirmation. Select a send hour from 08:00 to 21:00 Asia/Dhaka; quiet hours 22:00–07:59. Notifications are private, aggregate and deduplicated per linked account/day; unlink/relink resets preferences. Telegram is not end-to-end encrypted. A send is reserved before network delivery to prevent duplicates; an ambiguous delivery is not automatically retried. The summaries reflect data up to the selected hour.

Existing install: apply `supabase/migrations/202612270007_telegram_schedules.sql` after 006 (fresh: 001→007), then redeploy newest main. Reminders are not scheduled by deployment automatically. For an external trusted VM/worker, configure existing Supabase service-role variables, bot token and `TELEGRAM_SCHEDULE_ENABLED=1` privately. Run `python tools/run_telegram_schedule.py` for a safe dry-run; `python tools/run_telegram_schedule.py --apply --limit 20` performs one bounded rotating scan. Schedule that trusted command every minute or few minutes as capacity permits and monitor throughput; no public HTTP cron endpoint. A bounded scan can miss a sending hour if the runner is unavailable or under-provisioned. In local long-polling mode only, the same opt-in scheduler runs when TELEGRAM_SCHEDULE_ENABLED=1. Do not run long-polling and webhook simultaneously. The legacy unconditional TELEGRAM_DAILY_SUMMARY switch no longer sends summaries. No configuration or real notifications were changed in production. Keep public signup disabled pending private staging verification.

## V3 Phase 5 — private receipts and refresh stability

In web Transactions, attach a receipt to an existing entry, then confirm the upload. In Telegram, open the entry's receipt action, send a photo in your own private bot chat and confirm. Supported input is JPEG or PNG, up to 1 MB; the server validates, re-encodes to metadata-free JPEG, and limits each account to 20 receipts / 3 MB. No public receipt URLs or bank credentials are supported. Download or remove a receipt separately, or export your own receipt ZIP in Settings; the ledger JSON backup and receipts ZIP are separate. Deleting an entry/account removes the active receipt; old backups and Telegram chat history are separate. Do not send sensitive account numbers, PINs or OTPs. Telegram is not end-to-end encrypted.

Before deployment, back up the database and apply only missing migrations in order, including `202612270008_private_receipts.sql` after 007. Install requirements and redeploy, retaining private credential variables. The existing webhook configuration must allow message and callback_query. No scheduler or public signup is enabled by this change. On authenticated reload, the initial neutral loading screen hides both sign-in and financial content until session validation; transient failures offer retry instead of a misleading sign-in flash.

QA: `python -m unittest discover -s tests -v`, `node tests/postgres-receipts.mjs`, and `node tests/browser-auth-refresh.mjs` (Playwright with a Chromium executable). Use isolated fixtures only.

## V3 Phase 6 — natural Bangla/Banglish entries and bot language

Use Settings → Language / ভাষা (or `/language`) and choose বাংলা or English. The selection follows your linked account; English remains the default. Apply migration `202612280009_telegram_locale.sql` after 008 before redeploying. The bot accepts Bangla, Banglish and English input independently of the display language; known category names and wallet aliases are resolved only within your own account. User-entered names and notes are not changed in the ledger.

Examples (common deterministic language patterns; not an AI model):
- `Dhar dilam Rohan ke 500 TK cash` or `Rohan ke 500 TK dhar dilam cash theke`
- `Loan dilam 2000 Rohan ke cash` or `Loan dilam 2000 Rohan cash`; `Loan nilam 500 Karim bkash`
- `রোহানকে ৫০০ টাকা বিকাশ থেকে ধার দিলাম` / `রোহানের কাছ থেকে ১০০০ টাকা ধার নিলাম`
- `Rohan theke 200 tk ferot pailam` / `Dhar er TK ferot pailam`
- `খাবারে ১০০ টাকা খরচ করলাম cash থেকে` / `baba theke 500 tk pailam bkash e`
- `cash theke bkash e 500 tk transfer korlam`

Natural-language forms detect clear actions and amounts; missing names, wallets or types are asked through guided forms, multiple wallets/amounts or uncertain directions are not silently guessed. Confirm the preview; nothing is saved without confirmation for natural-language forms. Explicit older `/lend`, compact aliases, +/− and transfer syntax retain their existing behavior. Bangla menu, prompts, common validation messages, reports and reminder settings use localized labels; commands, custom names/notes and unsupported technical errors retain their original text. No external AI API, bank/MFS transfer or real payment occurs.

### Artwork themes
PocketLedger offers two selectable themes: **06 · Illustrated Everyday** (default display) and **03 · Bangla Pocketbook**. Choose one directly in the dashboard header or under Settings → Preferences; the signed-in profile remembers it across devices. Existing legacy theme values display Illustrated Everyday until changed. Both designs use the same live ledger data and all existing features. No database migration is required for the artwork/theme update. The two illustrations are local SVG assets served by the application.
