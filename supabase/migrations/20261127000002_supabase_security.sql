-- Supabase only. Not run by the server's own tests, which use plain Postgres
-- where the `auth` schema and the storage tables do not exist.
--
-- 1. Tie rows to real accounts, so deleting an account deletes its data.
-- 2. Row level security: a signed-in user may read their own rows through
--    Supabase's API and nothing else. The game server connects with the
--    database password (or the service role), which is not subject to this.
-- 3. A private bucket for scans and maps. Phones upload and download only
--    through short-lived signed links the server hands out.

alter table profiles add constraint profiles_user foreign key (id) references auth.users (id) on delete cascade;
alter table scans    add constraint scans_user    foreign key (owner) references auth.users (id) on delete cascade;
alter table maps     add constraint maps_user     foreign key (owner) references auth.users (id) on delete cascade;

alter table profiles enable row level security;
alter table scans    enable row level security;
alter table maps     enable row level security;

create policy "read own profile" on profiles for select using (auth.uid() = id);
create policy "read own scans"   on scans    for select using (auth.uid() = owner);
create policy "read own maps"    on maps     for select using (auth.uid() = owner);

insert into storage.buckets (id, name, public) values ('fortirl', 'fortirl', false) on conflict (id) do nothing;
