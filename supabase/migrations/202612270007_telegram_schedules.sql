-- Recurring templates and opt-in Telegram schedule. No automatic financial actions.
alter table public.pocketledger_users add column if not exists telegram_schedule text not null default '{}';
create or replace function public.pocketledger_ui_recurring(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_ref text,p_token text,p_version bigint,p_now bigint,p_created text)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint;epoch bigint;prefs text;r public.pocketledger_telegram_ui%rowtype;d jsonb;op text;target jsonb;v jsonb;old jsonb;eid bigint;f text;status text='saved';
 nm text;k text;a bigint;w bigint;cat text;v_due text;freq text;enabled smallint;
begin
 select telegram_id,telegram_linked_at,telegram_schedule into linked,epoch,prefs from public.pocketledger_users where id=p_user for update;
 if not found or linked is null or linked is distinct from p_telegram or p_message_date<epoch then return jsonb_build_object('status','unlinked');end if;
 if p_ref is null or p_ref!~'^ui:[0-9]+$' then return jsonb_build_object('status','invalid');end if;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then return jsonb_build_object('status','already');end if;
 select * into r from public.pocketledger_telegram_ui where user_id=p_user and telegram_id=p_telegram and linked_at=epoch and expires>p_now;
 if not found or r.token<>p_token then return jsonb_build_object('status','stale');end if;
 if r.stage='done' then return jsonb_build_object('status','already');end if;
 if r.version<>p_version or r.stage<>'confirm' then return jsonb_build_object('status','stale');end if;
 d=r.state::jsonb;op=d->>'operation';target=d->'target';v=d->'values';
 if op='schedule_pref' then
   if prefs is distinct from d->>'old' then status='changed';
   elsif jsonb_typeof(v) is distinct from 'object' or not (v ?& array['due','budget','daily','weekly','hour'])
       or (select count(*) from jsonb_object_keys(v))<>5
       or jsonb_typeof(v->'due')<>'boolean' or jsonb_typeof(v->'budget')<>'boolean' or jsonb_typeof(v->'daily')<>'boolean' or jsonb_typeof(v->'weekly')<>'boolean'
       or jsonb_typeof(v->'hour') is distinct from 'number' or (v->>'hour')!~'^[0-9]{1,2}$' or (v->>'hour')::int not between 8 and 21 then status='invalid';
   else update public.pocketledger_users set telegram_schedule=v::text where id=p_user;end if;
 elsif d->>'table'='recurring' and op in ('plan_create','plan_update','plan_delete') then
   if op<>'plan_create' then
     eid=(target->>'id')::bigint;
     select to_jsonb(x) into old from public.pocketledger_recurring x where user_id=p_user and id=eid for update nowait;
     if old is null then status='changed';else
       foreach f in array array['id','name','kind','amount','wallet_id','category','due','interval','active'] loop
         if old->f is distinct from target->f then status='changed';exit;end if;
       end loop;
     end if;
   end if;
   if status='saved' and op='plan_delete' then delete from public.pocketledger_recurring where user_id=p_user and id=eid;
   elsif status='saved' then
     nm=v->>'name';k=v->>'kind';a=(v->>'amount')::bigint;w=(v->>'wallet_id')::bigint;cat=v->>'category';v_due=v->>'due';freq=v->>'interval';enabled=(v->>'active')::smallint;
     if nm is null or btrim(nm)='' or length(nm)>60 or k is null or k not in ('income','expense') or a is null or a<=0 or a>10000000000
         or w is null or not exists(select 1 from public.pocketledger_wallets where user_id=p_user and id=w) or cat is null or btrim(cat)='' or length(cat)>60
         or v_due is null or v_due!~'^\d{4}-\d{2}-\d{2}$' or v_due::date::text<>v_due
         or freq is null or freq not in ('weekly','monthly','yearly') or enabled is null or enabled not in (0,1) then status='invalid';
     elsif op='plan_create' then insert into public.pocketledger_recurring(user_id,name,kind,amount,wallet_id,category,due,interval,active) values(p_user,nm,k,a,w,cat,v_due,freq,enabled);
     else update public.pocketledger_recurring set name=nm,kind=k,amount=a,wallet_id=w,category=cat,due=v_due,interval=freq,active=enabled where user_id=p_user and id=eid;end if;
   end if;
 else return jsonb_build_object('status','invalid');end if;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 update public.pocketledger_telegram_ui set stage=case when status='saved' then 'done' else 'cancelled' end,version=version+1 where user_id=p_user;
 return jsonb_build_object('status',status);
exception when lock_not_available then return jsonb_build_object('status','busy');
when invalid_text_representation or numeric_value_out_of_range or datetime_field_overflow or invalid_datetime_format then return jsonb_build_object('status','invalid');
end $$;

-- Atomically reserve one schedule delivery before network IO. Prefer at-most-once
-- over duplicate sends on ambiguous transport failure; a new period can notify.
create or replace function public.pocketledger_schedule_claim(p_user bigint,p_telegram bigint,p_epoch bigint,p_prefs text,p_key text)
returns boolean language plpgsql set search_path=pg_catalog,public as $$
declare claimed boolean;
begin
 perform 1 from public.pocketledger_users where id=p_user and telegram_id=p_telegram and telegram_linked_at=p_epoch and telegram_schedule=p_prefs for update;
 if not found or p_key is null or p_key!~'^schedule:[0-9]+:[0-9]{4}-[0-9]{2}-[0-9]{2}$' or split_part(p_key,':',2)<>p_epoch::text then return false;end if;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_key) on conflict do nothing returning true into claimed;
 return coalesce(claimed,false);
end $$;
revoke execute on function public.pocketledger_ui_recurring(bigint,bigint,bigint,text,text,bigint,bigint,text),public.pocketledger_schedule_claim(bigint,bigint,bigint,text,text) from public,anon,authenticated;
grant execute on function public.pocketledger_ui_recurring(bigint,bigint,bigint,text,text,bigint,bigint,text),public.pocketledger_schedule_claim(bigint,bigint,bigint,text,text) to service_role;
create or replace function public.pocketledger_schedule_unlink() returns trigger language plpgsql set search_path=pg_catalog,public as $$
begin
 if new.telegram_id is distinct from old.telegram_id or new.telegram_linked_at is distinct from old.telegram_linked_at then new.telegram_schedule='{}';end if;
 return new;
end $$;
drop trigger if exists pocketledger_schedule_unlink on public.pocketledger_users;
create trigger pocketledger_schedule_unlink before update of telegram_id,telegram_linked_at on public.pocketledger_users for each row execute function public.pocketledger_schedule_unlink();
