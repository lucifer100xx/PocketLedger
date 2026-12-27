-- V3 guided Telegram forms. Safe additive schema; no user or ledger reset.
alter table public.pocketledger_users add column if not exists telegram_ui_version smallint not null default 1;
create table if not exists public.pocketledger_telegram_ui(
 user_id bigint primary key references public.pocketledger_users(id) on delete cascade,
 telegram_id bigint not null,linked_at bigint not null,token text not null,version bigint not null,
 stage text not null,state text not null,expires bigint not null
);
alter table public.pocketledger_telegram_ui enable row level security;
revoke all on public.pocketledger_telegram_ui from public,anon,authenticated;
grant select,insert,update,delete on public.pocketledger_telegram_ui to service_role;

create or replace function public.pocketledger_cancel_unlinked_ui() returns trigger
language plpgsql set search_path=pg_catalog,public as $$
begin
 if old.telegram_id is distinct from new.telegram_id or old.telegram_linked_at<>new.telegram_linked_at then
   delete from public.pocketledger_telegram_ui where user_id=new.id;
 end if;
 return new;
end $$;
drop trigger if exists pocketledger_cancel_unlinked_ui on public.pocketledger_users;
create trigger pocketledger_cancel_unlinked_ui before update of telegram_id,telegram_linked_at
 on public.pocketledger_users for each row execute function public.pocketledger_cancel_unlinked_ui();

-- Each update is deduplicated and each button is bound to a token + revision.
create or replace function public.pocketledger_ui_put(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_ref text,p_expect text,p_version bigint,
 p_token text,p_stage text,p_state text,p_now bigint)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; linked_epoch bigint; r public.pocketledger_telegram_ui%rowtype; v bigint;
begin
 select telegram_id,telegram_linked_at into linked,linked_epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is distinct from p_telegram or linked is null or p_message_date<linked_epoch
 then return jsonb_build_object('status','unlinked');end if;
 select * into r from public.pocketledger_telegram_ui where user_id=p_user and telegram_id=p_telegram and linked_at=linked_epoch and expires>p_now;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then
   return jsonb_build_object('status','duplicate','row',case when r.user_id is null then null else to_jsonb(r) end);
 end if;
 if p_expect is not null and (r.user_id is null or r.token<>p_expect or r.version<>p_version) then
   return jsonb_build_object('status','stale','row',case when r.user_id is null then null else to_jsonb(r) end);
 end if;
 if p_ref is null or p_ref!~'^ui:[0-9]+$' or p_token is null or p_token!~'^[A-F0-9]{12}$'
 or p_stage is null or length(p_stage)>40 or p_state is null or length(p_state)>5000
 or (p_expect is not null and p_token<>p_expect) then return jsonb_build_object('status','invalid'); end if;
 perform p_state::jsonb;
 v=case when p_expect is null then 1 else p_version+1 end;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 insert into public.pocketledger_telegram_ui(user_id,telegram_id,linked_at,token,version,stage,state,expires)
 values(p_user,p_telegram,linked_epoch,p_token,v,p_stage,p_state,p_now+900)
 on conflict(user_id) do update set telegram_id=excluded.telegram_id,linked_at=excluded.linked_at,token=excluded.token,
 version=excluded.version,stage=excluded.stage,state=excluded.state,expires=excluded.expires returning * into r;
 return jsonb_build_object('status','ok','row',to_jsonb(r));
end $$;

create or replace function public.pocketledger_ui_commit(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_ref text,p_token text,p_version bigint,p_now bigint,p_created text)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; linked_epoch bigint; r public.pocketledger_telegram_ui%rowtype; d jsonb;e jsonb;
 k text;a bigint;w bigint;dst bigint;cat text;note text;person text;day date;due date;available bigint;eid bigint;fresh boolean;
begin
 select telegram_id,telegram_linked_at into linked,linked_epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is distinct from p_telegram or linked is null or p_message_date<linked_epoch
 then return jsonb_build_object('status','unlinked');end if;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then return jsonb_build_object('status','already');end if;
 select * into r from public.pocketledger_telegram_ui where user_id=p_user and telegram_id=p_telegram and linked_at=linked_epoch and expires>p_now;
 if not found or r.token<>p_token then return jsonb_build_object('status','stale');end if;
 if r.stage='done' then return jsonb_build_object('status','already');end if;
 if r.version<>p_version or r.stage<>'confirm' then return jsonb_build_object('status','stale');end if;
 d=r.state::jsonb;
 if d->>'operation' is distinct from 'entry' then return jsonb_build_object('status','invalid');end if;
 e=d->'entry';k=e->>'kind';a=(e->>'amount')::bigint;w=(e->>'wallet_id')::bigint;dst=(e->>'to_wallet')::bigint;
 cat=e->>'category';note=e->>'note';person=e->>'person';day=(e->>'day')::date;due=(e->>'loan_due')::date;
 if k is null or k not in ('income','expense','transfer','lend','collect','borrow','repay') or a is null or a<=0 or a>10000000000
 or cat is null or length(cat)>60 or btrim(cat)='' or note is null or length(note)>300 or person is null or length(person)>100
 or day is null or day>timezone('Asia/Dhaka',to_timestamp(p_now))::date
 or (k in ('lend','collect','borrow','repay') and btrim(person)='')
 or (due is not null and (k not in ('lend','borrow') or due<day))
 or not exists(select 1 from public.pocketledger_wallets where user_id=p_user and id=w)
 or (k='transfer' and (dst is null or dst=w or not exists(select 1 from public.pocketledger_wallets where user_id=p_user and id=dst)))
 or (k<>'transfer' and dst is not null)
 then return jsonb_build_object('status','invalid');end if;
 if k in ('collect','repay') then
   available=public.pocketledger_loan_outstanding(p_user,person,k);
   if a>available then
     insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
     update public.pocketledger_telegram_ui set stage='cancelled',version=version+1 where user_id=p_user;
     return jsonb_build_object('status','overpayment','outstanding',available);
   end if;
 end if;
 insert into public.pocketledger_entries(user_id,kind,amount,wallet_id,to_wallet,category,note,person,day,loan_due,source,created,ref)
 values(p_user,k,a,w,dst,cat,note,person,day::text,due,'telegram',p_created,'tgflow:'||r.token)
 on conflict(user_id,ref) do nothing returning id into eid;
 fresh=eid is not null;
 if fresh then insert into public.pocketledger_audit(user_id,action,entry_id,created) values(p_user,'add',eid,p_created);
 else select id into eid from public.pocketledger_entries where user_id=p_user and ref='tgflow:'||r.token;end if;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 update public.pocketledger_telegram_ui set stage='done',version=version+1 where user_id=p_user;
 return jsonb_build_object('status',case when fresh then 'saved' else 'already' end,'entry_id',eid);
exception when invalid_text_representation or numeric_value_out_of_range or datetime_field_overflow then
 return jsonb_build_object('status','invalid');
end $$;

revoke execute on function public.pocketledger_cancel_unlinked_ui(),
 public.pocketledger_ui_put(bigint,bigint,bigint,text,text,bigint,text,text,text,bigint),
 public.pocketledger_ui_commit(bigint,bigint,bigint,text,text,bigint,bigint,text) from public,anon,authenticated;
grant execute on function public.pocketledger_cancel_unlinked_ui(),
 public.pocketledger_ui_put(bigint,bigint,bigint,text,text,bigint,text,text,text,bigint),
 public.pocketledger_ui_commit(bigint,bigint,bigint,text,text,bigint,bigint,text) to service_role;
