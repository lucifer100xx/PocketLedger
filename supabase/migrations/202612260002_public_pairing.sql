-- Safe additive migration: keep existing accounts, balances, and Telegram bindings.
alter table public.pocketledger_users add column if not exists recovery_hash text;
alter table public.pocketledger_users add column if not exists telegram_linked_at bigint not null default 0;
alter table public.pocketledger_links add column if not exists claimed_telegram_id bigint;
alter table public.pocketledger_links add column if not exists confirmation_hash text;
-- Invalidate incomplete old link codes only; existing confirmed Telegram IDs remain.
delete from public.pocketledger_links where claimed_telegram_id is null;
create unique index if not exists pocketledger_link_one_per_user on public.pocketledger_links(user_id);
create table if not exists public.pocketledger_rate_limits (
 key text primary key, attempts integer not null, expires bigint not null
);
alter table public.pocketledger_rate_limits enable row level security;
revoke all on public.pocketledger_rate_limits from anon, authenticated;
grant select,insert,update,delete on public.pocketledger_rate_limits to service_role;

create or replace function public.pocketledger_public_ready() returns boolean
language sql stable set search_path = pg_catalog, public as $$
 select exists(select 1 from public.pocketledger_users);
$$;
create or replace function public.pocketledger_rate(p_key text,p_max integer,p_period integer,p_now bigint)
returns boolean language plpgsql set search_path = pg_catalog, public as $$
declare n integer;
begin
 delete from public.pocketledger_rate_limits where expires<=p_now and key in
   (select key from public.pocketledger_rate_limits where expires<=p_now limit 100);
 insert into public.pocketledger_rate_limits as r(key,attempts,expires)
 values(p_key,1,p_now+p_period)
 on conflict(key) do update set attempts=case when r.expires<=p_now then 1 else least(r.attempts+1,p_max+1) end,
 expires=case when r.expires<=p_now then excluded.expires else r.expires end
 returning attempts into n;
 return n<=p_max;
end $$;

create or replace function public.pocketledger_create_account(p_username text,p_password text,p_created text,p_mode text)
returns bigint language plpgsql set search_path=pg_catalog,public as $$
declare uid bigint; first_wallet bigint; 
begin
 perform pg_advisory_xact_lock(758190539);
 if p_mode='owner' and exists(select 1 from public.pocketledger_users) then return null; end if;
 if p_mode='public' and not exists(select 1 from public.pocketledger_users) then return null; end if;
 if p_mode not in ('owner','public','cli') then return null; end if;
 insert into public.pocketledger_users(username,password,theme,created) values(p_username,p_password,'sage',p_created) returning id into uid;
 insert into public.pocketledger_wallets(user_id,name,kind,opening) values(uid,'Cash','cash',0) returning id into first_wallet;
 insert into public.pocketledger_wallets(user_id,name,kind,opening) values(uid,'Bank','bank',0),(uid,'bKash','mfs',0),(uid,'Nagad','mfs',0),(uid,'Rocket','mfs',0);
 update public.pocketledger_users set default_wallet=first_wallet where id=uid;
 return uid;
end $$;

create or replace function public.pocketledger_new_link(p_user bigint,p_code text,p_expires bigint,p_now bigint)
returns boolean language plpgsql set search_path=pg_catalog,public as $$
declare uid bigint; linked bigint;
begin
 select id,telegram_id into uid,linked from public.pocketledger_users where id=p_user for update;
 if uid is null or linked is not null then return false; end if;
 delete from public.pocketledger_links where user_id=p_user;
 delete from public.pocketledger_links where expires<p_now and code in
 (select code from public.pocketledger_links where expires<p_now limit 100);
 insert into public.pocketledger_links(code,user_id,expires) values(p_code,p_user,p_expires);
 return true;
end $$;
create or replace function public.pocketledger_claim_link(p_code text,p_telegram bigint,p_confirmation text,p_now bigint)
returns boolean language plpgsql set search_path=pg_catalog,public as $$
declare uid bigint; existing bigint; affected integer;
begin
 select user_id into uid from public.pocketledger_links where code=p_code and expires>p_now;
 if uid is null then return false; end if;
 select telegram_id into existing from public.pocketledger_users where id=uid for update;
 if not found or existing is not null or exists(select 1 from public.pocketledger_users where telegram_id=p_telegram) then return false; end if;
 update public.pocketledger_links set claimed_telegram_id=p_telegram,confirmation_hash=p_confirmation
 where code=p_code and expires>p_now and claimed_telegram_id is null;
 get diagnostics affected=row_count;
 return affected=1;
end $$;
create or replace function public.pocketledger_confirm_link(p_user bigint,p_confirmation text,p_now bigint)
returns boolean language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; claimant bigint;
begin
 select telegram_id into linked from public.pocketledger_users where id=p_user for update;
 if not found or linked is not null then return false; end if;
 select claimed_telegram_id into claimant from public.pocketledger_links where user_id=p_user and confirmation_hash=p_confirmation and expires>p_now;
 if claimant is null then return false; end if;
 update public.pocketledger_users set telegram_id=claimant,telegram_linked_at=p_now where id=p_user;
 delete from public.pocketledger_links where user_id=p_user;
 return true;
exception when unique_violation then return false;
end $$;
create or replace function public.pocketledger_unlink(p_user bigint) returns boolean
language plpgsql set search_path=pg_catalog,public as $$
begin
 perform 1 from public.pocketledger_users where id=p_user for update;
 if not found then return false; end if;
 update public.pocketledger_users set telegram_id=null,telegram_linked_at=0 where id=p_user;
 delete from public.pocketledger_links where user_id=p_user;
 return true;
end $$;
create or replace function public.pocketledger_reset_password(p_username text,p_recovery text,p_password text)
returns boolean language plpgsql set search_path=pg_catalog,public as $$
declare uid bigint;
begin
 select id into uid from public.pocketledger_users where lower(username)=lower(p_username) and recovery_hash=p_recovery for update;
 if uid is null then return false; end if;
 update public.pocketledger_users set password=p_password,recovery_hash=null,telegram_id=null,telegram_linked_at=0 where id=uid;
 delete from public.pocketledger_sessions where user_id=uid;
 delete from public.pocketledger_links where user_id=uid;
 return true;
end $$;
-- Functions are invoker-only. Never expose them to Supabase anon/authenticated roles.
revoke execute on function public.pocketledger_public_ready() from public,anon,authenticated;
revoke execute on function public.pocketledger_rate(text,integer,integer,bigint) from public,anon,authenticated;
revoke execute on function public.pocketledger_create_account(text,text,text,text) from public,anon,authenticated;
revoke execute on function public.pocketledger_new_link(bigint,text,bigint,bigint) from public,anon,authenticated;
revoke execute on function public.pocketledger_claim_link(text,bigint,text,bigint) from public,anon,authenticated;
revoke execute on function public.pocketledger_confirm_link(bigint,text,bigint) from public,anon,authenticated;
revoke execute on function public.pocketledger_unlink(bigint) from public,anon,authenticated;
revoke execute on function public.pocketledger_reset_password(text,text,text) from public,anon,authenticated;
grant execute on function public.pocketledger_public_ready(),public.pocketledger_rate(text,integer,integer,bigint),
 public.pocketledger_create_account(text,text,text,text),public.pocketledger_new_link(bigint,text,bigint,bigint),
 public.pocketledger_claim_link(text,bigint,text,bigint),public.pocketledger_confirm_link(bigint,text,bigint),
 public.pocketledger_unlink(bigint),public.pocketledger_reset_password(text,text,text) to service_role;
create or replace function public.pocketledger_undo_telegram(p_user bigint,p_ref text,p_created text)
returns text language plpgsql set search_path=pg_catalog,public as $$
declare eid bigint; affected integer;
begin
 perform 1 from public.pocketledger_users where id=p_user for update;
 if not found then return 'none'; end if;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then return 'already'; end if;
 select id into eid from public.pocketledger_entries where user_id=p_user and source='telegram' and deleted=0 order by id desc limit 1 for update;
 if eid is null then return 'none'; end if;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 update public.pocketledger_entries set deleted=1 where user_id=p_user and id=eid;
 insert into public.pocketledger_audit(user_id,action,entry_id,created) values(p_user,'delete',eid,p_created);
 return 'done';
end $$;
revoke execute on function public.pocketledger_undo_telegram(bigint,text,text) from public,anon,authenticated;
grant execute on function public.pocketledger_undo_telegram(bigint,text,text) to service_role;
create or replace function public.pocketledger_issue_session(p_user bigint,p_expected text,p_token text,p_expires bigint,p_now bigint)
returns boolean language plpgsql set search_path=pg_catalog,public as $$
declare ph text;
begin
 select password into ph from public.pocketledger_users where id=p_user for update;
 if not found or (p_expected is not null and ph<>p_expected) then return false; end if;
 delete from public.pocketledger_sessions where expires<=p_now and token in
 (select token from public.pocketledger_sessions where expires<=p_now limit 100);
 insert into public.pocketledger_sessions(token,user_id,expires) values(p_token,p_user,p_expires);
 return true;
end $$;
revoke execute on function public.pocketledger_issue_session(bigint,text,text,bigint,bigint) from public,anon,authenticated;
grant execute on function public.pocketledger_issue_session(bigint,text,text,bigint,bigint) to service_role;
