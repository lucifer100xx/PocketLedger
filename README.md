# PocketLedger — Personal Finance Manager

A Telegram-first, responsive BDT expense manager with Sage Light, Emerald Dark and Navy Banking themes. One shared ledger powers the web app and Telegram bot: SQLite locally, Supabase Postgres in production (see `store.py` and `supabase/migrations/`). Accounts are isolated by user ID and database foreign keys. Registration is closed by default; production uses a one-time owner setup link (`/setup?token=...`, single account, expiring), then username/password sign-in only. This is a private beta, not a public release.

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
4. A link is single-use and expires in ten minutes. Only private chats from the linked Telegram user are accepted. Revoke access via Unlink on the website.

Examples:
- `+500 from baba` (family income in default wallet)
- `-100 food bkash` (food expense from bKash)
- `-৫০ riksha` (Bangla digits / Banglish transport)
- `transfer 500 cash to nagad` (own-account transfer, not spending)
- `/balance`, `/today`, `/month`, `/wallets`, `/undo`, `/due`, `/help`

Unrecognized descriptions go into Other; users can edit them on the website. Parsing uses rules, not an AI API. Income descriptions can become source labels. Amounts use integer poisha. Wallet balances can become negative to faithfully represent ledger corrections; reconcile to actual balances. Loans and transfer entries affect balances but aren't ordinary income/expenses. A savings goal is an earmark, not an actual wallet transfer. Recurring due items are only recorded when confirmed; the bot sends a daily summary and due reminders after 21:00 Dhaka time when running. The bot also reports budget limits at 80%+. It uses long polling; do not run multiple workers for one bot.

## Website
- Overview with current balances and selected month metrics, cashflow graph, spending breakdown
- Accounts: editable cash/bank/MFS/custom wallets, reconciliation
- Transactions: monthly filtering, search, edit, soft delete
- Budgets: category-specific or total, daily/monthly
- Goals, loans/dues, calendar, recurring income/bills
- Income sources, CSV and XLSX exports, browser Print → Save PDF
- Personal JSON backup/restore (only to an unused account to prevent destructive overwrite)
- Three themes, responsive mobile navigation, private sign-in and Telegram linking
- Website overview refreshes every 15 seconds while visible; other views refresh manually or upon mutations.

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
| PUBLIC_SIGNUP | 0. Keep disabled until public launch review. |
| TELEGRAM_BOT_USERNAME | empty; bot name for the deep link |
| TELEGRAM_BOT_TOKEN | required for worker only |

Production deployment: Vercel Python function (`api/index.py`, all routes rewritten to it) + Supabase Postgres. Apply `supabase/migrations/202612260001_pocketledger.sql`, then set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `PUBLIC_ORIGIN=https://pocketledger.zerostudio.tech`, `COOKIE_SECURE=1`, `PUBLIC_SIGNUP=0`, `POCKETLEDGER_SETUP_TOKEN_HASH` (sha256 hex of a one-time token) and `POCKETLEDGER_SETUP_EXPIRES` (unix time) in the hosting environment. Tables are `pocketledger_*` with RLS enabled and no anon policies; only the server's service-role key can reach them. `/health` queries the database, so an uptime ping keeps the free Supabase project awake. Telegram in production uses the webhook (`POST /api/telegram/webhook`, `TELEGRAM_BOT_TOKEN` + `TELEGRAM_WEBHOOK_SECRET` env, set the webhook with Telegram's setWebhook and the same secret); locally `python bot.py` long-polls instead. Personal backup files contain sensitive financial information; store them securely.

## Test
```
python -m unittest discover -s tests -v
node --check web/app.js
```
Tests use disposable DBs and mock Telegram updates; no live bot token, bank connection, or real payment. See PROGRESS.md.

## Public launch gate
The schema and every ledger operation are tenant-scoped, and Telegram linking is private and single-use. The MVP deliberately has closed registration. Before enabling public registration: independent security audit and realistic browser/mobile E2E, password-reset and account recovery, email/identity verification or invitation flow, consent/notification controls, abuse limits shared across processes, privacy policy and data deletion workflow, monitoring, backups/restore drills, and actual production Telegram webhook or single polling worker QA. Use a hardened production web gateway rather than relying on the development HTTP server for large public traffic. Consider PostgreSQL and durable job infrastructure for multiple instances. No automated bank or MFS API integration: entries are manually recorded. Production: pocketledger.zerostudio.tech (Vercel + Supabase), owner setup pending.
