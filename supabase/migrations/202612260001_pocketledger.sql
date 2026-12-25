-- PocketLedger production schema (Supabase Postgres).
-- Server-only access: RLS enabled, no anon/authenticated policies.
-- The Vercel function uses the service-role key.
create table if not exists public.pocketledger_users (
  id bigint generated always as identity primary key,
  username text not null,
  password text not null,
  telegram_id bigint unique,
  theme text default 'sage',
  default_wallet bigint,
  created text not null
);
create unique index if not exists pocketledger_users_username_ci
  on public.pocketledger_users (lower(username));

create table if not exists public.pocketledger_sessions (
  token text primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  expires bigint not null
);
create table if not exists public.pocketledger_links (
  code text primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  expires bigint not null
);
create table if not exists public.pocketledger_wallets (
  id bigint generated always as identity primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  name text not null,
  kind text not null,
  opening bigint not null default 0,
  unique (user_id, id)
);
create unique index if not exists pocketledger_wallets_name_ci
  on public.pocketledger_wallets (user_id, lower(name));

create table if not exists public.pocketledger_entries (
  id bigint generated always as identity primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  kind text not null,
  amount bigint not null check (amount > 0),
  wallet_id bigint not null,
  to_wallet bigint,
  category text not null,
  note text not null,
  person text not null default '',
  day text not null,
  source text not null,
  created text not null,
  deleted smallint not null default 0,
  ref text,
  unique (user_id, ref),
  foreign key (user_id, wallet_id) references public.pocketledger_wallets(user_id, id),
  foreign key (user_id, to_wallet) references public.pocketledger_wallets(user_id, id)
);
create index if not exists pocketledger_entries_user_day
  on public.pocketledger_entries (user_id, day, deleted);

create table if not exists public.pocketledger_budgets (
  id bigint generated always as identity primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  category text not null,
  period text not null,
  limit_amount bigint not null,
  unique (user_id, category, period)
);
create table if not exists public.pocketledger_goals (
  id bigint generated always as identity primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  name text not null,
  target bigint not null,
  saved bigint not null default 0,
  due text
);
create table if not exists public.pocketledger_recurring (
  id bigint generated always as identity primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  name text not null,
  kind text not null,
  amount bigint not null,
  wallet_id bigint not null,
  category text not null,
  due text not null,
  interval text not null,
  active smallint not null default 1,
  foreign key (user_id, wallet_id) references public.pocketledger_wallets(user_id, id)
);
create table if not exists public.pocketledger_bot_state (
  key text primary key,
  value text not null
);
create table if not exists public.pocketledger_notifications (
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  key text not null,
  primary key (user_id, key)
);
create table if not exists public.pocketledger_audit (
  id bigint generated always as identity primary key,
  user_id bigint not null references public.pocketledger_users(id) on delete cascade,
  action text not null,
  entry_id bigint,
  created text not null
);

alter table public.pocketledger_users enable row level security;
alter table public.pocketledger_sessions enable row level security;
alter table public.pocketledger_links enable row level security;
alter table public.pocketledger_wallets enable row level security;
alter table public.pocketledger_entries enable row level security;
alter table public.pocketledger_budgets enable row level security;
alter table public.pocketledger_goals enable row level security;
alter table public.pocketledger_recurring enable row level security;
alter table public.pocketledger_bot_state enable row level security;
alter table public.pocketledger_notifications enable row level security;
alter table public.pocketledger_audit enable row level security;
