-- V3: private guided wallet metadata, budgets and goals. No wallet deletion.
alter table public.pocketledger_users add column if not exists telegram_planning_version smallint not null default 1;
create or replace function public.pocketledger_ui_plan(
 p_user bigint,p_telegram bigint,p_message_date bigint,p_ref text,p_token text,p_version bigint,p_now bigint,p_created text)
returns jsonb language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint;epoch bigint;r public.pocketledger_telegram_ui%rowtype;d jsonb;t text;op text;target jsonb;v jsonb;
 old jsonb;eid bigint;keys text[];f text;status text='saved';nm text;k text;v_opening bigint;cat text;v_period text;lim bigint;goal_target bigint;goal_saved bigint;v_due text;
begin
 select telegram_id,telegram_linked_at into linked,epoch from public.pocketledger_users where id=p_user for update;
 if not found or linked is null or linked is distinct from p_telegram or p_message_date<epoch then return jsonb_build_object('status','unlinked');end if;
 if p_ref is null or p_ref!~'^ui:[0-9]+$' then return jsonb_build_object('status','invalid');end if;
 if exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=p_ref) then return jsonb_build_object('status','already');end if;
 select * into r from public.pocketledger_telegram_ui where user_id=p_user and telegram_id=p_telegram and linked_at=epoch and expires>p_now;
 if not found or r.token<>p_token then return jsonb_build_object('status','stale');end if;
 if r.stage='done' then return jsonb_build_object('status','already');end if;
 if r.version<>p_version or r.stage<>'confirm' then return jsonb_build_object('status','stale');end if;
 d=r.state::jsonb;t=d->>'table';op=d->>'operation';target=d->'target';v=d->'values';
 if t is null or t not in ('wallets','budgets','goals') or op is null or op not in ('plan_create','plan_update','plan_delete') or (t='wallets' and op='plan_delete') then return jsonb_build_object('status','invalid');end if;
 if op<>'plan_create' then
   eid=(target->>'id')::bigint;
   if t='wallets' then select to_jsonb(w) into old from public.pocketledger_wallets w where user_id=p_user and id=eid for update nowait;keys=array['id','name','kind','opening'];
   elsif t='budgets' then select to_jsonb(b) into old from public.pocketledger_budgets b where user_id=p_user and id=eid for update nowait;keys=array['id','category','period','limit_amount'];
   else select to_jsonb(g) into old from public.pocketledger_goals g where user_id=p_user and id=eid for update nowait;keys=array['id','name','target','saved','due'];end if;
   if old is null then status='changed';else
     foreach f in array keys loop if old->f is distinct from target->f then status='changed';exit;end if;end loop;
   end if;
 end if;
 if status='saved' and op='plan_delete' then
   if t='budgets' then delete from public.pocketledger_budgets where user_id=p_user and id=eid;
   else delete from public.pocketledger_goals where user_id=p_user and id=eid;end if;
 elsif status='saved' and t='wallets' then
   nm=v->>'name';k=v->>'kind';v_opening=(v->>'opening')::bigint;
   if nm is null or btrim(nm)='' or length(nm)>60 or k is null or k not in ('cash','bank','mfs','other') or v_opening is null or v_opening<0 or v_opening>10000000000 or (op='plan_update' and v_opening<>(old->>'opening')::bigint) then status='invalid';
   elsif exists(select 1 from public.pocketledger_wallets w where w.user_id=p_user and lower(w.name)=lower(nm) and (eid is null or w.id<>eid)) then status='conflict';
   elsif op='plan_create' then insert into public.pocketledger_wallets(user_id,name,kind,opening) values(p_user,nm,k,v_opening);
   else update public.pocketledger_wallets set name=nm,kind=k where user_id=p_user and id=eid;end if;
 elsif status='saved' and t='budgets' then
   cat=v->>'category';v_period=v->>'period';lim=(v->>'limit_amount')::bigint;
   if cat is null or btrim(cat)='' or length(cat)>60 or v_period is null or v_period not in ('daily','monthly') or lim is null or lim<=0 or lim>10000000000 or (op='plan_update' and (cat<>old->>'category' or v_period<>old->>'period')) then status='invalid';
   elsif op='plan_create' then insert into public.pocketledger_budgets(user_id,category,period,limit_amount) values(p_user,cat,v_period,lim);
   else update public.pocketledger_budgets set limit_amount=lim where user_id=p_user and id=eid;end if;
 elsif status='saved' and t='goals' then
   nm=v->>'name';goal_target=(v->>'target')::bigint;goal_saved=(v->>'saved')::bigint;v_due=v->>'due';
   if nm is null or btrim(nm)='' or length(nm)>60 or goal_target is null or goal_target<=0 or goal_target>10000000000 or goal_saved is null or goal_saved<0 or goal_saved>10000000000 or (v_due is not null and (v_due!~'^\d{4}-\d{2}-\d{2}$' or v_due::date::text<>v_due)) then status='invalid';
   elsif op='plan_create' then insert into public.pocketledger_goals(user_id,name,target,saved,due) values(p_user,nm,goal_target,goal_saved,v_due);
   else update public.pocketledger_goals set name=nm,target=goal_target,saved=goal_saved,due=v_due where user_id=p_user and id=eid;end if;
 end if;
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref);
 update public.pocketledger_telegram_ui set stage=case when status='saved' then 'done' else 'cancelled' end,version=version+1 where user_id=p_user;
 return jsonb_build_object('status',status);
exception when unique_violation or lock_not_available then
 insert into public.pocketledger_notifications(user_id,key) values(p_user,p_ref) on conflict do nothing;
 update public.pocketledger_telegram_ui set stage='cancelled',version=version+1 where user_id=p_user;
 return jsonb_build_object('status','conflict');
when invalid_text_representation or numeric_value_out_of_range or datetime_field_overflow or invalid_datetime_format then return jsonb_build_object('status','invalid');
end $$;
revoke execute on function public.pocketledger_ui_plan(bigint,bigint,bigint,text,text,bigint,bigint,text) from public,anon,authenticated;
grant execute on function public.pocketledger_ui_plan(bigint,bigint,bigint,text,text,bigint,bigint,text) to service_role;
