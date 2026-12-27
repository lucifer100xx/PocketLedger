-- Private normalized JPEG receipts; existing ledger and bindings unchanged.
alter table public.pocketledger_users add column if not exists receipt_version smallint not null default 1;
create unique index if not exists pocketledger_entries_user_id on public.pocketledger_entries(user_id,id);
create table if not exists public.pocketledger_receipts(
 user_id bigint not null references public.pocketledger_users(id) on delete cascade,
 entry_id bigint not null,mime text not null check(mime='image/jpeg'),bytes integer not null check(bytes between 1 and 1000000),
 sha256 text not null check(sha256~'^[a-f0-9]{64}$'),data text not null check(length(data)<=1334000),created text not null,
 primary key(user_id,entry_id),foreign key(user_id,entry_id) references public.pocketledger_entries(user_id,id) on delete cascade);
alter table public.pocketledger_receipts enable row level security;
revoke all on public.pocketledger_receipts from public,anon,authenticated;
grant select,insert,delete on public.pocketledger_receipts to service_role;
create or replace function public.pocketledger_receipt_save(p_user bigint,p_entry bigint,p_image jsonb,p_telegram jsonb)
returns text language plpgsql set search_path=pg_catalog,public as $$
declare linked bigint;epoch bigint;n integer;total bigint;sz integer;raw bytea;r public.pocketledger_telegram_ui%rowtype;ref text;
begin
 select telegram_id,telegram_linked_at into linked,epoch from public.pocketledger_users where id=p_user for update;
 if not found then return 'stale';end if;
 if p_telegram is not null then
   ref=p_telegram->>'ref';
   if linked is null or linked is distinct from (p_telegram->>'id')::bigint or p_telegram->>'date' is null or (p_telegram->>'date')::bigint<epoch or ref is null or ref!~'^ui:[0-9]+$' then return 'stale';end if;
   select * into r from public.pocketledger_telegram_ui where user_id=p_user and telegram_id=linked and linked_at=epoch and expires>extract(epoch from clock_timestamp())::bigint;
   if not found or r.token is distinct from p_telegram->>'token' or r.version is distinct from (p_telegram->>'version')::bigint or r.stage<>'confirm' or r.state::jsonb->>'operation'<>'receipt_attach' or (r.state::jsonb->>'entry_id')::bigint is distinct from p_entry or exists(select 1 from public.pocketledger_notifications where user_id=p_user and key=ref) then return 'stale';end if;
 end if;
 perform 1 from public.pocketledger_entries where user_id=p_user and id=p_entry and deleted=0 for update nowait;
 if not found then return 'stale';end if;
 if exists(select 1 from public.pocketledger_receipts where user_id=p_user and entry_id=p_entry) then return 'exists';end if;
 sz=(p_image->>'bytes')::int;
 if sz is null or sz not between 1 and 1000000 or p_image->>'mime' is distinct from 'image/jpeg' or p_image->>'sha256' is null or p_image->>'sha256'!~'^[a-f0-9]{64}$' or p_image->>'data' is null or length(p_image->>'data')>1334000 or p_image->>'created' is null then return 'invalid';end if;
 raw=decode(p_image->>'data','base64');
 if octet_length(raw)<>sz or substring(raw from 1 for 3)<>decode('ffd8ff','hex') or encode(sha256(raw),'hex') is distinct from p_image->>'sha256' then return 'invalid';end if;
 select count(*),coalesce(sum(bytes),0) into n,total from public.pocketledger_receipts where user_id=p_user;
 if n>=20 or total+sz>3000000 then return 'quota';end if;
 insert into public.pocketledger_receipts(user_id,entry_id,mime,bytes,sha256,data,created) values(p_user,p_entry,'image/jpeg',sz,p_image->>'sha256',p_image->>'data',p_image->>'created');
 if p_telegram is not null then
   insert into public.pocketledger_notifications(user_id,key) values(p_user,ref);
   update public.pocketledger_telegram_ui set stage='done',state='{}',version=version+1 where user_id=p_user;
 end if;
 return 'saved';
exception when unique_violation then return 'exists';when lock_not_available then return 'stale';when invalid_text_representation or numeric_value_out_of_range then return 'invalid';
end $$;
revoke execute on function public.pocketledger_receipt_save(bigint,bigint,jsonb,jsonb) from public,anon,authenticated;
grant execute on function public.pocketledger_receipt_save(bigint,bigint,jsonb,jsonb) to service_role;
create or replace function public.pocketledger_receipt_entry_deleted() returns trigger language plpgsql set search_path=pg_catalog,public as $$
begin if new.deleted=1 then delete from public.pocketledger_receipts where user_id=new.user_id and entry_id=new.id;end if;return new;end $$;
drop trigger if exists pocketledger_receipt_entry_deleted on public.pocketledger_entries;
create trigger pocketledger_receipt_entry_deleted after update of deleted on public.pocketledger_entries for each row execute function public.pocketledger_receipt_entry_deleted();
