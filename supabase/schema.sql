-- CUT multi-user data schema. Safe to run repeatedly.
create extension if not exists pgcrypto;
create table if not exists public.cut_meals (
  id uuid primary key default gen_random_uuid(), user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  day text not null, eaten_at timestamptz not null default now(), title text not null, kcal int not null,
  kcal_low int not null, kcal_high int not null, protein real not null default 0, carbs real not null default 0,
  fat real not null default 0,
  confidence text not null,
  portion real not null default 1,
  thumb text,
  detail jsonb not null default '{}'::jsonb
);
create table if not exists public.cut_workouts (
  id uuid primary key default gen_random_uuid(), user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  day text not null, done_at timestamptz not null default now(), exercise text not null, equipment text not null default '',
  sets int not null default 0,
  reps int not null default 0,
  kg real,
  source text not null check (source in ('photo_auto','photo_chip','manual')),
  as_planned boolean not null default false
);
create table if not exists public.cut_days (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  day text not null,
  steps int,
  active_kcal int,
  distance_km real,
  source text,
  synced_at timestamptz not null default now(),
  primary key (user_id, day)
);
create table if not exists public.cut_settings (
  user_id uuid primary key default auth.uid() references auth.users(id) on delete cascade,
  target_kcal int not null default 2000, plan jsonb, updated_at timestamptz not null default now()
);
create table if not exists public.cut_usage (
  user_id uuid not null references auth.users(id) on delete cascade, day text not null, n int not null default 0,
  primary key (user_id, day)
);
create table if not exists public.cut_total (day text primary key, n int not null default 0);
create index if not exists cut_meals_user_day_idx on public.cut_meals(user_id, day);
create index if not exists cut_workouts_user_day_idx on public.cut_workouts(user_id, day);
alter table public.cut_meals enable row level security;
alter table public.cut_workouts enable row level security;
alter table public.cut_days enable row level security;
alter table public.cut_settings enable row level security;
alter table public.cut_usage enable row level security;
alter table public.cut_total enable row level security;
drop policy if exists cut_meals_owner on public.cut_meals;
create policy cut_meals_owner on public.cut_meals for all using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists cut_workouts_owner on public.cut_workouts;
create policy cut_workouts_owner on public.cut_workouts for all using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists cut_days_owner on public.cut_days;
create policy cut_days_owner on public.cut_days for all using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists cut_settings_owner on public.cut_settings;
create policy cut_settings_owner on public.cut_settings for all using (user_id = auth.uid()) with check (user_id = auth.uid());
drop policy if exists cut_usage_read_owner on public.cut_usage;
create policy cut_usage_read_owner on public.cut_usage for select using (user_id = auth.uid());
revoke insert, update, delete on public.cut_usage from anon, authenticated;
grant select on public.cut_usage to authenticated;
revoke all on public.cut_total from public, anon, authenticated;
create table if not exists public.cut_config (key text primary key, value text not null);
alter table public.cut_config enable row level security;
revoke all on public.cut_config from public, anon, authenticated;
revoke all on public.cut_total from public, anon, authenticated;
drop function if exists public.cut_bump_total(int);
drop function if exists public.cut_bump_total(int, text);
drop function if exists public.cut_bump_named(text, int, int, text);
drop function if exists public.cut_bump_usage();
drop function if exists public.cut_bump_usage(int);
create or replace function public.cut_bump_named(name text, weight int, cap int, proof text)
returns jsonb language plpgsql security definer set search_path = public, pg_temp as $$
declare
  today_key text := to_char(now() at time zone 'Asia/Singapore', 'YYYY-MM-DD');
  bump int := greatest(1, least(200, coalesce(weight, 1)));
  current_n int;
  stored_proof text;
begin
  select value into stored_proof from public.cut_config where key = 'cap_proof_sha256';
  if stored_proof is null or stored_proof = '__CAP_PROOF_SHA256__'
      or encode(sha256(convert_to(coalesce(proof, ''), 'UTF8')), 'hex') <> stored_proof then
    return jsonb_build_object('allowed', false, 'used', 0, 'limit', cap, 'reason', 'proof');
  end if;
  perform pg_advisory_xact_lock(hashtext('cut_named:' || name));
  select n into current_n from public.cut_total where day = name for update;
  current_n := coalesce(current_n, 0);
  if current_n + bump > cap then
    return jsonb_build_object('allowed', false, 'used', current_n, 'limit', cap);
  end if;
  insert into public.cut_total(day, n) values (name, bump)
    on conflict (day) do update set n = public.cut_total.n + bump returning n into current_n;
  return jsonb_build_object('allowed', true, 'used', current_n, 'limit', cap);
end;
$$;
create or replace function public.cut_bump_total(weight int, proof text)
returns jsonb language sql security definer set search_path = public, pg_temp as $$
  select public.cut_bump_named(
    'total:' || to_char(now() at time zone 'Asia/Singapore', 'YYYY-MM-DD'), weight, 200, proof
  );
$$;
create or replace function public.cut_bump_usage(weight int default 1)
returns jsonb language plpgsql security definer set search_path = public, pg_temp as $$
declare
  USER_DAILY_LIMIT constant int := 5;
  caller_id uuid := auth.uid();
  today_key text := to_char(now() at time zone 'Asia/Singapore', 'YYYY-MM-DD');
  current_n int;
  total_n int;
  bump int := greatest(1, least(5, coalesce(weight, 1)));
begin
  if caller_id is null then raise exception 'authentication required' using errcode = '42501'; end if;
  perform pg_advisory_xact_lock(hashtext('cut_named:total:' || today_key));
  select n into total_n from public.cut_total where day = 'total:' || today_key for update;
  total_n := coalesce(total_n, 0);
  select n into current_n from public.cut_usage where user_id = caller_id and day = today_key for update;
  current_n := coalesce(current_n, 0);
  if current_n + bump > USER_DAILY_LIMIT or total_n + bump > 200 then
    return jsonb_build_object('allowed', false, 'used', current_n, 'limit', USER_DAILY_LIMIT);
  end if;
  insert into public.cut_usage(user_id, day, n) values (caller_id, today_key, bump)
    on conflict (user_id, day) do update set n = public.cut_usage.n + bump returning n into current_n;
  insert into public.cut_total(day, n) values ('total:' || today_key, bump)
    on conflict (day) do update set n = public.cut_total.n + bump;
  return jsonb_build_object('allowed', true, 'used', current_n, 'limit', USER_DAILY_LIMIT);
end;
$$;
create or replace function public.cut_delete_my_data()
returns void language plpgsql security invoker set search_path = public, pg_temp as $$
begin
  delete from public.cut_meals where user_id = auth.uid();
  delete from public.cut_workouts where user_id = auth.uid();
  delete from public.cut_days where user_id = auth.uid();
  delete from public.cut_settings where user_id = auth.uid();
end;
$$;
revoke all on function public.cut_bump_usage(int) from public, anon;
grant execute on function public.cut_bump_usage(int) to authenticated;
revoke all on function public.cut_bump_named(text, int, int, text) from public;
grant execute on function public.cut_bump_named(text, int, int, text) to anon, authenticated;
revoke all on function public.cut_bump_total(int, text) from public;
grant execute on function public.cut_bump_total(int, text) to anon, authenticated;
revoke all on function public.cut_delete_my_data() from public, anon;
grant execute on function public.cut_delete_my_data() to authenticated;
insert into public.cut_config(key, value) values ('cap_proof_sha256', '__CAP_PROOF_SHA256__') on conflict (key) do update set value = excluded.value where excluded.value <> '__CAP_PROOF_SHA256__';
