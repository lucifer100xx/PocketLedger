# PocketLedger — Multi-user Telegram public beta

All users use **the same Telegram bot**. Each user has a separate web account and ledger, with independent wallets, entries, budgets, reports, and Telegram binding. Never create one bot per account.

## Existing production
As checked Dec 26, the live public configuration reported `signup:false` and an empty bot username. We did NOT read private entries, apply production SQL, configure a real bot, or change hosting settings. The code in this release must be deployed after its database migration. Do not reuse a setup token shared in chat.

## Release steps (operator; no secrets in chat or Git)
1. Sign into the existing owner account. Before opening signup, back up your production database through your normal protected procedure. For a new Supabase project run `supabase/migrations/202612260001_pocketledger.sql` first. For an existing PocketLedger installation apply **`202612260002_public_pairing.sql`** in Supabase SQL Editor. It does not delete user accounts, entries, budgets or established Telegram bindings; it invalidates incomplete old linking codes only. Then apply the new additive `202612270003_telegram_loans.sql` before using Telegram loan confirmations and due dates. If pairing migration 002 was already applied, run only 003. Test on an isolated Supabase project first.
2. Deploy this revision to Vercel with `PUBLIC_SIGNUP=0` initially. Configure these environment variables in Vercel Production (use separate staging/preview credentials if testing):
   - `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (server only, never frontend).
   - `PUBLIC_ORIGIN=https://pocketledger.zerostudio.tech`, `COOKIE_SECURE=1`.
   - `TELEGRAM_BOT_USERNAME=<your actual BotFather username without @>`.
   - `TELEGRAM_BOT_TOKEN=<your private BotFather token>`.
   - `TELEGRAM_WEBHOOK_SECRET=<random 32–256 URL-safe characters>`.
   - Keep the webhook secret identical on Vercel and your private operator machine. Generate securely (e.g. `python -c "import secrets;print(secrets.token_urlsafe(32))"` in your private terminal); do not post the output.
3. On your own computer, from the repository, run `python tools/configure_telegram.py` to validate the bot identity and current webhook. Run `python tools/configure_telegram.py --apply` to register the webhook; the script asks for secrets in hidden terminal prompts and shows the exact bot and target before applying. It keeps pending updates and checks the resulting destination. Do not run a polling worker for a webhook-enabled bot. See the [official Telegram API](https://core.telegram.org/bots/api#setwebhook).
4. Verify the owner can connect (or retain existing confirmed binding). For a staging public test with a separate bot/database or explicitly authorized isolated accounts, enable `PUBLIC_SIGNUP=1` after owner setup, HTTPS, database migration and bot settings. Test two real Telegram accounts with separate website profiles, wrong-code rejection, unlink and recovery. Verify the bot updates only its matching user's ledger, and normal users cannot register before owner setup. Use synthetic entries only.
5. Once tested, set `PUBLIC_SIGNUP=1` in Vercel Production and redeploy. Production signup also requires HTTPS cookies, initialized database/migration, and configured bot username/token/webhook secret; otherwise Register stays unavailable. `GET /api/config` returns public flags only. `bot_configured` verifies configuration format, not Telegram delivery; real webhook test is still required. If a public check fails, set PUBLIC_SIGNUP=0 and redeploy without deleting data. Existing accounts can continue signing in.
6. Monitor abuse, database limits, response times, and backups. Before broad launch, perform an independent privacy/security review and realistic production traffic test. Add Vercel WAF limits and operator backup retention where appropriate. Account deletion removes active records, not preexisting Telegram messages or copies in encrypted operator backups.

## Telegram loans upgrade (existing paired installation)
1. Back up production securely, then run only `supabase/migrations/202612270003_telegram_loans.sql` in the existing project's SQL Editor (fresh deployments apply 001, 002, 003 in order). The new tables/RPCs are server-only; existing rows, wallet balances, user profiles and confirmed Telegram links are preserved.
2. Deploy the newest main commit on Vercel (or redeploy if Git already triggered it). Keep the current Supabase project, service-role key, bot credentials, webhook and signup settings. If the migration has not yet been applied, old ordinary ledger commands still work; new confirmation/due functionality reports that the migration is missing.
3. With your own isolated test profile or staging account, send a loan example from README. Verify the preview does not change balances, then confirm its one-time code. Verify the web Loans & dues page updates and another account cannot see the record. Repeat the confirmation; verify only one ledger entry. Test partial/full settlement, /loan, /due and /undo. Do not use a webhook + local polling worker simultaneously.
4. Private scheduled loan counts require both user Due reminders and /loanreminders on, plus an operator-enabled scheduler. Vercel webhook alone does not schedule reminders; /due works on demand. No contacts other than the linked account owner are messaged.

## User instructions
1. Open the website, Create account (username, not email; use a unique password of 12+ characters).
2. Settings → Generate recovery code; keep it private. A password reset using this one-time code revokes all sessions and Telegram access; re-link afterward.
3. Telegram bot → Generate secure link → Open Telegram → Start.
4. The bot gives a confirmation code; copy it into **Confirm connection** on the signed-in website within 10 minutes.
5. Send `+500 from baba`, `-100 food`, `/balance`. The dashboard should show the user's own ৳400 if initial balance was zero.
6. Unlink from the website to revoke future access. No group chats or other account access. Bot chat history exists independently; do not enter financial institution passwords, PINs, OTPs or card data.

## Verification
Local automated tests use disposable SQLite, simulated Telegram updates and HTTP sessions; browser QA verifies two independent accounts and 320/393/1440px layouts. PostgreSQL migration/RPC SQL was exercised using an isolated PostgreSQL engine (PGlite), including existing binding preservation, atomic link confirmation, rate limits, recovery, undo, and anon/authenticated RPC access denial. This is not a real Supabase/PostgREST or live Telegram delivery test.

Optional repeatable local checks: `python -m unittest discover -s tests -v`, `node --check web/app.js`, and (in a disposable tools directory) install `@electric-sql/pglite` and `playwright`; set `PL_PGLITE_MODULE` / `PL_PLAYWRIGHT_MODULE` to their absolute module entry points if not installed in this checkout. Run `node tests/postgres-smoke.mjs`, `node tests/postgres-loans.mjs` and `node tests/browser-smoke.mjs` (install Chromium or set `PLAYWRIGHT_CHROMIUM_EXECUTABLE`). They only use fixtures.

## V3 guided Telegram deployment
Run additive migration `202612270004_telegram_guided.sql` after existing 003; no account/ledger reset is required. Deploy the newer main, preserve existing database, signup and bot settings, then run the updated `tools/configure_telegram.py --apply` privately. It requests the same existing webhook secret and bot token and includes callback_query alongside message updates, then verifies both endpoint and button support. Test menu, Confirm/Cancel and two independently linked users with synthetic records. Never put credentials in chat or Git.

## V3 Phase 2 management deployment
After 004, apply additive `202612270005_telegram_management.sql` and deploy newest main. Existing accounts, balances, and Telegram bindings are retained. The management RPC is service-role only. Confirm that a linked user can edit an own entry, cannot edit another user's entry, cannot confirm a stale preview or a loan change that would leave excess settlement, and receives a CSV only from their confirmed private chat. No new Telegram permissions are needed beyond message and callback_query. Keep public signup closed before the existing staging/security gate.

## V3 planning deployment
Apply additive `202612270006_telegram_planning.sql` after 005, then redeploy. The service-role-only planning RPC applies confirmed private wallet metadata, budget and goal mutations, with no wallet deletion or real payments. Verify two separate linked users, stale web edits, retries, and private data isolation. Existing credentials and webhook configuration do not change.

## V3 recurring and reminder deployment
Apply additive `202612270007_telegram_schedules.sql` after 006; redeploy. Existing templates and existing binding remain, all new schedules default off. Test confirmed recurring changes, pause/resume, and distinct private users with a staging bot. For automatic reminders, an authorized operator must separately enable `TELEGRAM_SCHEDULE_ENABLED=1` and run the trusted external scheduler `python tools/run_telegram_schedule.py --apply --limit 20` periodically (dry-run by default). No public scheduler route or automatic deployment; verify quiet hours, opt-in, unlink reset, and deduplication before enabling real sending. See README for capacity and at-most-once limitations.
