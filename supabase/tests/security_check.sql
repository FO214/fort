-- Checks both migrations on a plain Postgres, with stand-ins for the parts
-- only Supabase has (the auth schema, auth.uid(), the storage tables).
--
-- Run from the repository root, as a database superuser, on a scratch database:
--   createdb fort_supa_check && psql -v ON_ERROR_STOP=1 -q -t -d fort_supa_check -f supabase/tests/security_check.sql
--   dropdb fort_supa_check
--
-- It prints what each kind of visitor can see and do. Expected output is at
-- the bottom of this file. It proves the SQL is valid and the rules say what
-- they were meant to; it does not prove a real Supabase project behaves the
-- same, which nobody has yet tried.

create schema auth;
create schema storage;
create table auth.users (id uuid primary key);
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create table storage.buckets (id text primary key, name text not null, public boolean default false);

\i supabase/migrations/20261127000001_init.sql
\i supabase/migrations/20261127000002_supabase_security.sql

insert into auth.users values ('11111111-1111-1111-1111-111111111111'), ('22222222-2222-2222-2222-222222222222');
insert into profiles (id, name) values ('11111111-1111-1111-1111-111111111111', 'Ada'), ('22222222-2222-2222-2222-222222222222', 'Bo');
insert into scans (id, owner, name, map_id) values ('s_a', '11111111-1111-1111-1111-111111111111', 'A', 'm_a'), ('s_b', '22222222-2222-2222-2222-222222222222', 'B', 'm_b');
insert into scans (id, owner, name, map_id, kind, capture_bytes) values ('s_c', '11111111-1111-1111-1111-111111111111', 'C', 'm_c', 'import', 3000000000);
insert into maps (id, owner, name, status, data) values ('m_a', '11111111-1111-1111-1111-111111111111', 'A', 'playable', '{}'), ('m_b', '22222222-2222-2222-2222-222222222222', 'B', 'playable', '{}');

-- Someone signed in, coming through Supabase's own API rather than the game server.
do $$ begin create role authenticated nologin; exception when duplicate_object then null; end $$;
grant usage on schema public, auth to authenticated;
grant select, insert, update, delete on profiles, scans, maps to authenticated;
set role authenticated;

set request.jwt.claim.sub = '11111111-1111-1111-1111-111111111111';
select 'ada sees: ' || (select count(*) from profiles) || ' profile, scans ' || (select string_agg(id, ',' order by id) from scans) || ', maps ' || (select string_agg(id, ',') from maps);
set request.jwt.claim.sub = '22222222-2222-2222-2222-222222222222';
select 'bo sees: ' || (select string_agg(name, ',') from profiles) || ', scans ' || (select string_agg(id, ',') from scans) || ', maps ' || (select string_agg(id, ',') from maps);
set request.jwt.claim.sub = '';
select 'signed out sees: ' || (select count(*) from profiles) + (select count(*) from scans) + (select count(*) from maps) || ' rows';

set request.jwt.claim.sub = '11111111-1111-1111-1111-111111111111';
do $$ begin
  begin
    insert into maps (id, owner, name, status, data) values ('m_x', '11111111-1111-1111-1111-111111111111', 'X', 'playable', '{}');
    raise exception 'a signed-in user could insert a map directly';
  exception when insufficient_privilege then raise notice 'insert by a user: refused';
  end;
end $$;
with gone as (delete from maps where id = 'm_a' returning 1) select 'rows a user could delete: ' || count(*) from gone;
reset role;

delete from auth.users where id = '11111111-1111-1111-1111-111111111111';
select 'after deleting ada''s account: ' || (select count(*) from profiles) || ' profile, ' || (select count(*) from scans) || ' scan, ' || (select count(*) from maps) || ' map left';

do $$ begin
  begin
    insert into scans (id, owner, name, map_id, kind) values ('s_z', '22222222-2222-2222-2222-222222222222', 'Z', 'm_z', 'hologram');
    raise exception 'a scan of an unknown kind was accepted';
  exception when check_violation then raise notice 'a scan of an unknown kind: refused';
  end;
end $$;
select 'bucket ' || id || ': ' || case when public then 'PUBLIC' else 'private' end from storage.buckets;

-- Expected:
--   ada sees: 1 profile, scans s_a,s_c, maps m_a
--   bo sees: Bo, scans s_b, maps m_b
--   signed out sees: 0 rows
--   NOTICE:  insert by a user: refused
--   rows a user could delete: 0
--   after deleting ada's account: 1 profile, 1 scan, 1 map left
--   NOTICE:  a scan of an unknown kind: refused
--   bucket fortirl: private
