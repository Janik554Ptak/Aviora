-- The whole Supabase database of Aviora. Run it once in the SQL editor of a new project.
-- Allow a person to register:  insert into private.allowed_emails (email) values ('name@example.com');
-- Open registration to all:    update private.registration set only_allowed = false;

-- Tables of the signed-in people. Everybody reads and changes only their own rows.
create table public.profiles (
  user_id uuid primary key default auth.uid() references auth.users (id) on delete cascade,
  first_name text not null default '' check (char_length(first_name) <= 60),
  last_name text not null default '' check (char_length(last_name) <= 60),
  birth_year smallint check (birth_year between 1900 and 2100),
  gender text not null default '' check (gender in ('', 'woman', 'man', 'other')),
  origin text not null default '' check (origin ~ '^([A-Z]{2})?$'),
  postal_code text not null default '' check (char_length(postal_code) <= 12),
  country text not null default '' check (country ~ '^([A-Z]{2})?$'),
  town jsonb check (town is null or (jsonb_typeof(town) = 'object' and octet_length(town::text) <= 500)),
  updated_at timestamptz not null default now()
);

create table public.settings (
  user_id uuid primary key default auth.uid() references auth.users (id) on delete cascade,
  data jsonb not null default '{}' check (jsonb_typeof(data) = 'object' and octet_length(data::text) <= 10000),
  updated_at timestamptz not null default now()
);

create table public.searches (
  id uuid primary key,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  name text not null default '' check (char_length(name) <= 300),
  params jsonb not null default '{}' check (jsonb_typeof(params) = 'object' and octet_length(params::text) <= 30000),
  data text check (octet_length(data) <= 1000000),
  deleted boolean not null default false,
  updated_at timestamptz not null default now(),
  expires_at timestamptz not null default now() + interval '7 days'
);

create table public.saved (
  id uuid primary key,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  kind text not null check (kind in ('favorite', 'route')),
  data text check (octet_length(data) <= 300000),
  deleted boolean not null default false,
  updated_at timestamptz not null default now()
);

create index searches_by_user on public.searches (user_id, updated_at);
create index searches_by_end on public.searches (expires_at);
create index saved_by_user on public.saved (user_id, updated_at);

alter table public.profiles enable row level security;
alter table public.settings enable row level security;
alter table public.searches enable row level security;
alter table public.saved enable row level security;

create policy "own rows" on public.profiles for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "own rows" on public.settings for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "own rows" on public.searches for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "own rows" on public.saved for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

revoke all on public.profiles, public.settings, public.searches, public.saved from public, anon, authenticated;
grant select, insert, update, delete on public.profiles, public.settings, public.searches, public.saved to authenticated;

-- Helpers that the API does not expose.
create schema private;
revoke all on schema private from public, anon, authenticated;

create function private.stamp() returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  if tg_table_name = 'searches' then
    new.expires_at := now() + interval '7 days';
  end if;
  return new;
end $$;

-- Marks of deleted rows do not use up the limit, there may be ten times more of them.
create function private.limit_rows() returns trigger language plpgsql security definer set search_path = '' as $$
declare
  living bigint;
  everything bigint;
begin
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(new.user_id::text || tg_table_name, 0));
  execute pg_catalog.format('select count(*) filter (where not deleted), count(*) from public.%I where user_id = $1 and id <> $2', tg_table_name) into living, everything using new.user_id, new.id;
  if living >= tg_argv[0]::bigint or everything >= 10 * tg_argv[0]::bigint then
    raise exception 'too many rows' using errcode = 'P0001', hint = tg_table_name;
  end if;
  return new;
end $$;

create trigger stamp before insert or update on public.profiles for each row execute function private.stamp();
create trigger stamp before insert or update on public.settings for each row execute function private.stamp();
create trigger stamp before insert or update on public.searches for each row execute function private.stamp();
create trigger stamp before insert or update on public.saved for each row execute function private.stamp();
create trigger limit_rows before insert on public.searches for each row execute function private.limit_rows('100');
create trigger limit_rows before insert on public.saved for each row execute function private.limit_rows('300');

-- Who may register. only_allowed = false opens it to everybody.
create table private.registration (
  one boolean primary key default true check (one),
  only_allowed boolean not null default true,
  max_users integer not null default 200
);
insert into private.registration default values;
create table private.allowed_emails (email text primary key check (email = lower(email)), added_at timestamptz not null default now());

create function private.check_registration() returns trigger language plpgsql security definer set search_path = '' as $$
declare
  rule private.registration;
begin
  select * into rule from private.registration;
  if rule.only_allowed and not exists (select 1 from private.allowed_emails a where a.email = lower(new.email)) then
    raise exception 'registration is by invitation' using errcode = 'P0001';
  end if;
  if (select count(*) from auth.users) >= rule.max_users then
    raise exception 'registration is full' using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger check_registration before insert on auth.users for each row execute function private.check_registration();

-- A person removes their own account, their rows go with it.
create function public.delete_account() returns void language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then
    raise exception 'not signed in' using errcode = '42501';
  end if;
  delete from auth.users where id = auth.uid();
end $$;
revoke all on function public.delete_account() from public, anon, authenticated;
grant execute on function public.delete_account() to authenticated;

-- Everybody in one table, only for the owner of the database. Passwords are not here, auth.users keeps just their hash.
create view private.people as
  select u.email, p.first_name, p.last_name, extract(year from now())::int - p.birth_year as age, p.gender, p.origin, p.town ->> 'label' as city, p.postal_code, p.country, u.created_at as registered_at, u.email_confirmed_at is not null as confirmed, u.last_sign_in_at
  from auth.users u left join public.profiles p on p.user_id = u.id;

revoke all on all functions in schema private from public, anon, authenticated;
revoke all on all tables in schema private from public, anon, authenticated;

-- Every night: old searches, old marks of deleted things and registrations nobody confirmed.
create extension if not exists pg_cron;
select cron.schedule('delete-old', '10 3 * * *', $$
  delete from public.searches where expires_at < now();
  delete from public.saved where deleted and updated_at < now() - interval '90 days';
  delete from auth.users where email_confirmed_at is null and phone_confirmed_at is null and last_sign_in_at is null and created_at < now() - interval '7 days';
  delete from cron.job_run_details where end_time < now() - interval '14 days';
$$);
