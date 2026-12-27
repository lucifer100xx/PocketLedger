-- Additive migration: preserve existing accounts, entries, balances and bindings.
alter table public.pocketledger_entries add column if not exists loan_due date;
alter table public.pocketledger_users add column if not exists loan_reminders smallint not null default 0;
create table if not exists public.pocketledger_telegram_loan_drafts (
 id bigint generated always as identity primary key,
 user_id bigint not null references public.pocketledger_users(id) on delete cascade,
 ref text not null, code text not null, telegram_id bigint not null, linked_at bigint not null,
 kind text not null check(kind in ('lend','collect','borrow','repay')),
 amount bigint not null check(amount>0), wallet_id bigint not null,
 person text not null, day text not null, loan_due date,
 created bigint not null, expires bigint not null,
 status text not null default 'pending' check(status in ('pending','confirmed','cancelled','expired')),
 entry_id bigint, unique(user_id,ref), unique(user_id,code),
 foreign key(user_id,wallet_id) references public.pocketledger_wallets(user_id,id) on delete cascade
);
create index if not exists pocketledger_loan_drafts_user_created on public.pocketledger_telegram_loan_drafts(user_id,created);
create index if not exists pocketledger_entries_loans on public.pocketledger_entries(user_id,kind,day,id)
 where deleted=0 and kind in ('lend','collect','borrow','repay');
alter table public.pocketledger_telegram_loan_drafts enable row level security;
revoke all on public.pocketledger_telegram_loan_drafts from public,anon,authenticated;
grant select,insert,update,delete on public.pocketledger_telegram_loan_drafts to service_role;
grant usage,select on sequence public.pocketledger_telegram_loan_drafts_id_seq to service_role;

-- Synchronize ordinary web loan writes and confirmations on the account row.
create or replace function public.pocketledger_lock_loan_write() returns trigger
language plpgsql set search_path=pg_catalog,public as $$
begin
 if new.kind in ('lend','collect','borrow','repay') then
   perform 1 from public.pocketledger_users where id=new.user_id for update;
 elsif tg_op='UPDATE' then
   if old.kind in ('lend','collect','borrow','repay') then
     perform 1 from public.pocketledger_users where id=new.user_id for update;
   end if;
 end if;
 return new;
end $$;
drop trigger if exists pocketledger_loan_write_lock on public.pocketledger_entries;
create trigger pocketledger_loan_write_lock before insert or update of kind,amount,person,deleted,loan_due
 on public.pocketledger_entries for each row execute function public.pocketledger_lock_loan_write();

create or replace function public.pocketledger_cancel_unlinked_loans() returns trigger
language plpgsql set search_path=pg_catalog,public as $$
begin
 if old.telegram_id is distinct from new.telegram_id or old.telegram_linked_at<>new.telegram_linked_at then
   update public.pocketledger_telegram_loan_drafts set status='cancelled' where user_id=new.id and status='pending';
   new.loan_reminders=0;
 end if;
 return new;
end $$;
drop trigger if exists pocketledger_cancel_unlinked_loan_drafts on public.pocketledger_users;
create trigger pocketledger_cancel_unlinked_loan_drafts before update of telegram_id,telegram_linked_at
 on public.pocketledger_users for each row execute function public.pocketledger_cancel_unlinked_loans();

create or replace function public.pocketledger_loan_outstanding(p_user bigint,p_person text,p_kind text)
returns bigint language sql stable set search_path=pg_catalog,public as $$
 select greatest(0,coalesce(sum(case when kind in ('lend','borrow') then amount else -amount end),0))::bigint
 from public.pocketledger_entries where user_id=p_user and deleted=0
 and lower(regexp_replace(btrim(person),'[[:space:]]+',' ','g'))=lower(regexp_replace(btrim(p_person),'[[:space:]]+',' ','g'))
 and ((p_kind in ('lend','collect') and kind in ('lend','collect')) or (p_kind in ('borrow','repay') and kind in ('borrow','repay')));
$$;

create or replace function public.pocketledger_stage_loan(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_ref text,p_code text,
 p_kind text,p_amount bigint,p_wallet bigint,p_person text,p_day date,p_due date,p_now bigint)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; linked_epoch bigint; d public.pocketledger_telegram_loan_drafts%rowtype; available bigint;
begin
 if p_message_date<p_now-600 or p_message_date>p_now+60 then return jsonb_build_object('status','stale'); end if;
 select telegram_id,telegram_linked_at into linked,linked_epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is distinct from p_telegram or linked is null or p_message_date<linked_epoch then return jsonb_build_object('status','unlinked'); end if;
 select * into d from public.pocketledger_telegram_loan_drafts where user_id=p_user and ref=p_ref;
 if found then
   if d.status='pending' and d.expires<=p_now then
     update public.pocketledger_telegram_loan_drafts set status='expired' where id=d.id and user_id=p_user returning * into d;
   end if;
   return jsonb_build_object('status',d.status,'draft',to_jsonb(d));
 end if;
 if p_ref is null or p_ref !~ '^tgloan:[0-9]+$' or p_code is null or p_code !~ '^[A-F0-9]{8}$'
 or p_kind is null or p_kind not in ('lend','collect','borrow','repay')
 or p_amount is null or p_amount<=0 or p_amount>10000000000
 or p_person is null or btrim(p_person)='' or length(p_person)>100 or p_day is null
 or p_day>timezone('Asia/Dhaka',to_timestamp(p_now))::date
 or (p_due is not null and (p_kind not in ('lend','borrow') or p_due<p_day))
 or not exists(select 1 from public.pocketledger_wallets where user_id=p_user and id=p_wallet)
 then return jsonb_build_object('status','invalid'); end if;
 if p_kind in ('collect','repay') then
   available=public.pocketledger_loan_outstanding(p_user,p_person,p_kind);
   if p_amount>available then return jsonb_build_object('status','overpayment','outstanding',available); end if;
 end if;
 delete from public.pocketledger_telegram_loan_drafts where user_id=p_user and created<p_now-2592000;
 insert into public.pocketledger_telegram_loan_drafts(user_id,ref,code,telegram_id,linked_at,kind,amount,wallet_id,person,day,loan_due,created,expires)
 values(p_user,p_ref,p_code,p_telegram,linked_epoch,p_kind,p_amount,p_wallet,p_person,p_day::text,p_due,p_now,p_now+600) returning * into d;
 return jsonb_build_object('status','pending','draft',to_jsonb(d));
end $$;

create or replace function public.pocketledger_confirm_loan(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_code text,p_now bigint,p_created text)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; linked_epoch bigint; d public.pocketledger_telegram_loan_drafts%rowtype; available bigint; eid bigint; fresh boolean;
begin
 if p_message_date<p_now-600 or p_message_date>p_now+60 then return jsonb_build_object('status','stale'); end if;
 select telegram_id,telegram_linked_at into linked,linked_epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is distinct from p_telegram or linked is null or p_message_date<linked_epoch then return jsonb_build_object('status','unlinked'); end if;
 select * into d from public.pocketledger_telegram_loan_drafts q
 where q.user_id=p_user and q.code=p_code and q.telegram_id=p_telegram and q.linked_at=linked_epoch;
 if not found then return jsonb_build_object('status','invalid'); end if;
 if d.status<>'pending' then return jsonb_build_object('status',d.status); end if;
 if d.expires<=p_now then
   update public.pocketledger_telegram_loan_drafts set status='expired' where user_id=p_user and id=d.id;
   return jsonb_build_object('status','expired');
 end if;
 if d.kind in ('collect','repay') then
   available=public.pocketledger_loan_outstanding(p_user,d.person,d.kind);
   if d.amount>available then
     update public.pocketledger_telegram_loan_drafts set status='cancelled' where user_id=p_user and id=d.id;
     return jsonb_build_object('status','overpayment','outstanding',available);
   end if;
 end if;
 insert into public.pocketledger_entries(user_id,kind,amount,wallet_id,category,note,person,day,source,created,ref,loan_due)
 values(p_user,d.kind,d.amount,d.wallet_id,'Loans',initcap(d.kind)||' · '||d.person,d.person,d.day,'telegram',p_created,d.ref,d.loan_due)
 on conflict(user_id,ref) do nothing returning id into eid;
 fresh=eid is not null;
 if fresh then insert into public.pocketledger_audit(user_id,action,entry_id,created) values(p_user,'add',eid,p_created);
 else select id into eid from public.pocketledger_entries where user_id=p_user and ref=d.ref; end if;
 update public.pocketledger_telegram_loan_drafts set status='confirmed',entry_id=eid where user_id=p_user and id=d.id;
 return jsonb_build_object('status',case when fresh then 'saved' else 'confirmed' end,'draft',to_jsonb(d));
end $$;

create or replace function public.pocketledger_cancel_loan(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_code text,p_now bigint)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; linked_epoch bigint; d public.pocketledger_telegram_loan_drafts%rowtype; result text;
begin
 if p_message_date<p_now-600 or p_message_date>p_now+60 then return jsonb_build_object('status','stale'); end if;
 select telegram_id,telegram_linked_at into linked,linked_epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is distinct from p_telegram or linked is null or p_message_date<linked_epoch then return jsonb_build_object('status','unlinked'); end if;
 select * into d from public.pocketledger_telegram_loan_drafts q where q.user_id=p_user and q.code=p_code and q.telegram_id=p_telegram and q.linked_at=linked_epoch;
 if not found then return jsonb_build_object('status','invalid'); end if;
 if d.status<>'pending' then return jsonb_build_object('status',d.status); end if;
 result=case when d.expires<=p_now then 'expired' else 'cancelled' end;
 update public.pocketledger_telegram_loan_drafts set status=result where user_id=p_user and id=d.id;
 return jsonb_build_object('status',result);
end $$;

-- A retry of an empty/blocked undo must never undo a later transaction.
create or replace function public.pocketledger_undo_telegram(p_user bigint,p_ref text,p_created text)
returns text language plpgsql set search_path=pg_catalog,public as $$
declare e public.pocketledger_entries%rowtype;
begin
 perform 1 from public.pocketledger_users where id=p_user for update;
 if not found then return 'none'; end if;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then return 'already'; end if;
 select * into e from public.pocketledger_entries where user_id=p_user and source='telegram' and deleted=0 order by id desc limit 1 for update nowait;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 if e.id is null then return 'none'; end if;
 if e.kind in ('lend','borrow') and e.amount>public.pocketledger_loan_outstanding(p_user,e.person,e.kind) then return 'blocked'; end if;
 update public.pocketledger_entries set deleted=1 where user_id=p_user and id=e.id;
 insert into public.pocketledger_audit(user_id,action,entry_id,created) values(p_user,'delete',e.id,p_created);
 return 'done';
exception when lock_not_available then
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref) on conflict do nothing;
 return 'busy';
end $$;

revoke execute on function public.pocketledger_lock_loan_write(),public.pocketledger_cancel_unlinked_loans(),
 public.pocketledger_loan_outstanding(bigint,text,text),public.pocketledger_stage_loan(bigint,bigint,bigint,text,text,text,bigint,bigint,text,date,date,bigint),
 public.pocketledger_confirm_loan(bigint,bigint,bigint,text,bigint,text),public.pocketledger_cancel_loan(bigint,bigint,bigint,text,bigint),
 public.pocketledger_undo_telegram(bigint,text,text) from public,anon,authenticated;
grant execute on function public.pocketledger_lock_loan_write(),public.pocketledger_cancel_unlinked_loans(),
 public.pocketledger_loan_outstanding(bigint,text,text),public.pocketledger_stage_loan(bigint,bigint,bigint,text,text,text,bigint,bigint,text,date,date,bigint),
 public.pocketledger_confirm_loan(bigint,bigint,bigint,text,bigint,text),public.pocketledger_cancel_loan(bigint,bigint,bigint,text,bigint),
 public.pocketledger_undo_telegram(bigint,text,text) to service_role;
