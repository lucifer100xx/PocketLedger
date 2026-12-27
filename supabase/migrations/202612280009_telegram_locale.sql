-- Per-profile Telegram language preference. Existing users retain English.
alter table public.pocketledger_users add column if not exists telegram_locale text not null default 'en' check(telegram_locale in ('en','bn'));
-- Existing service-role only table access and RLS remain unchanged.
