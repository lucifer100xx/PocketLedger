-- V3 Phase 2 management confirmations. All existing records remain unchanged.
alter table public.pocketledger_users add column if not exists telegram_management_version smallint not null default 1;

create or replace function public.pocketledger_ui_loan_net(p_user bigint,p_person text,p_kind text)
returns bigint language sql stable set search_path=pg_catalog,public as $$
 select coalesce(sum(case when kind in ('lend','borrow') then amount else -amount end),0)::bigint
 from public.pocketledger_entries where user_id=p_user and deleted=0
 and lower(regexp_replace(btrim(person),'[[:space:]]+',' ','g'))=lower(regexp_replace(btrim(p_person),'[[:space:]]+',' ','g'))
 and ((p_kind in ('lend','collect') and kind in ('lend','collect')) or (p_kind in ('borrow','repay') and kind in ('borrow','repay')));
$$;

create or replace function public.pocketledger_ui_manage(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_ref text,p_token text,p_version bigint,p_now bigint,p_created text)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint; linked_epoch bigint;r public.pocketledger_telegram_ui%rowtype;d jsonb;target jsonb;n jsonb;e public.pocketledger_entries%rowtype;
 op text;field text;status text='saved';endstage text='done';k text;a bigint;w bigint;dst bigint;cat text;v_note text;v_person text;v_day date;due date;
 oldgroup text;newgroup text;oldkey text;newkey text;oldsign bigint;newsign bigint;oldnet bigint;newnet bigint;
begin
 select telegram_id,telegram_linked_at into linked,linked_epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is distinct from p_telegram or linked is null or p_message_date<linked_epoch then return jsonb_build_object('status','unlinked');end if;
 if p_ref is null or p_ref!~'^ui:[0-9]+$' then return jsonb_build_object('status','invalid');end if;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then return jsonb_build_object('status','already');end if;
 select * into r from public.pocketledger_telegram_ui where user_id=p_user and telegram_id=p_telegram and linked_at=linked_epoch and expires>p_now;
 if not found or r.token<>p_token then return jsonb_build_object('status','stale');end if;
 if r.stage='done' then return jsonb_build_object('status','already');end if;
 if r.version<>p_version or r.stage<>'confirm' then return jsonb_build_object('status','stale');end if;
 d=r.state::jsonb;op=d->>'operation';
 if op is null or op not in ('entry_edit','entry_delete','entry_undo','csv_export') then return jsonb_build_object('status','invalid');end if;
 if op<>'csv_export' then
   target=d->'target';
   select * into e from public.pocketledger_entries where user_id=p_user and id=(target->>'id')::bigint and deleted=0 for update nowait;
   if not found then status='changed';end if;
   if status='saved' then
     foreach field in array array['id','kind','amount','wallet_id','to_wallet','category','note','person','day','loan_due','source','created','deleted','ref'] loop
       if (to_jsonb(e)->field) is distinct from (target->field) then status='changed';exit;end if;
     end loop;
   end if;
   if status='saved' and op='entry_undo' and (e.source<>'telegram' or e.id is distinct from
       (select id from public.pocketledger_entries where user_id=p_user and source='telegram' and deleted=0 order by id desc limit 1))
   then status='changed';end if;
   if status='saved' and op='entry_edit' then
     n=d->'entry';k=n->>'kind';a=(n->>'amount')::bigint;w=(n->>'wallet_id')::bigint;dst=(n->>'to_wallet')::bigint;
     cat=n->>'category';v_note=n->>'note';v_person=n->>'person';v_day=(n->>'day')::date;due=(n->>'loan_due')::date;
     if k is null or k<>e.kind or a is null or a<=0 or a>10000000000
       or cat is null or btrim(cat)='' or length(cat)>60 or v_note is null or length(v_note)>300 or v_person is null or length(v_person)>100
       or v_day is null or v_day>timezone('Asia/Dhaka',to_timestamp(p_now))::date
       or (k in ('lend','collect','borrow','repay') and btrim(v_person)='')
       or (due is not null and (k not in ('lend','borrow') or due<v_day))
       or not exists(select 1 from public.pocketledger_wallets where user_id=p_user and id=w)
       or (k='transfer' and (dst is null or dst=w or not exists(select 1 from public.pocketledger_wallets where user_id=p_user and id=dst)))
       or (k<>'transfer' and dst is not null)
     then status='invalid';end if;
   end if;
   if status='saved' and e.kind in ('lend','collect','borrow','repay') then
     oldgroup=case when e.kind in ('lend','collect') then 'r' else 'p' end;
     oldkey=lower(regexp_replace(btrim(e.person),'[[:space:]]+',' ','g'));
     oldsign=e.amount*case when e.kind in ('lend','borrow') then 1 else -1 end;
     oldnet=public.pocketledger_ui_loan_net(p_user,e.person,e.kind);
     if op='entry_edit' then
       newgroup=case when k in ('lend','collect') then 'r' else 'p' end;
       newkey=lower(regexp_replace(btrim(v_person),'[[:space:]]+',' ','g'));
       newsign=a*case when k in ('lend','borrow') then 1 else -1 end;
       if oldgroup=newgroup and oldkey=newkey then
         if oldnet-oldsign+newsign<least(0,oldnet) then status='loan_blocked';end if;
       else
         newnet=public.pocketledger_ui_loan_net(p_user,v_person,k);
         if oldnet-oldsign<least(0,oldnet) or newnet+newsign<least(0,newnet) then status='loan_blocked';end if;
       end if;
     elsif oldnet-oldsign<least(0,oldnet) then status='loan_blocked';end if;
   end if;
   if status='saved' then
     if op='entry_edit' then
       update public.pocketledger_entries set amount=a,wallet_id=w,to_wallet=dst,category=cat,note=v_note,person=v_person,day=v_day::text,loan_due=due
       where user_id=p_user and id=e.id;
     else update public.pocketledger_entries set deleted=1 where user_id=p_user and id=e.id;end if;
     insert into public.pocketledger_audit(user_id,action,entry_id,created) values(p_user,case when op='entry_edit' then 'edit' else 'delete' end,e.id,p_created);
   end if;
 end if;
 if status<>'saved' then endstage='cancelled';end if;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 update public.pocketledger_telegram_ui set stage=endstage,version=version+1 where user_id=p_user;
 return jsonb_build_object('status',status);
exception when lock_not_available then
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref) on conflict do nothing;
 return jsonb_build_object('status','busy');
when invalid_text_representation or numeric_value_out_of_range or datetime_field_overflow then return jsonb_build_object('status','invalid');
end $$;
revoke execute on function public.pocketledger_ui_loan_net(bigint,text,text),
 public.pocketledger_ui_manage(bigint,bigint,bigint,text,text,bigint,bigint,text) from public,anon,authenticated;
grant execute on function public.pocketledger_ui_loan_net(bigint,text,text),
 public.pocketledger_ui_manage(bigint,bigint,bigint,text,text,bigint,bigint,text) to service_role;
