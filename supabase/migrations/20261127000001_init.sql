-- FortIRL: accounts, scans and saved maps.
--
-- The game server reads and writes these tables with the project's database
-- connection (it is the only writer). Phones never touch them directly; they
-- ask the server. Row level security is switched on in the next migration so
-- that stays true even if a table is ever exposed through Supabase's own API.

create table if not exists profiles (
  id          uuid primary key,                 -- the Supabase auth user's id
  name        text not null default '',
  created_at  timestamptz not null default now()
);

-- One upload on its way to becoming a map.
create table if not exists scans (
  id              text primary key,
  owner           uuid not null,
  name            text not null,
  map_id          text not null,                -- the id the finished map will have
  status          text not null default 'uploading'
                    check (status in ('uploading', 'queued', 'processing', 'playable', 'complete', 'failed')),
  stage           text not null default '',     -- what the pipeline is doing right now
  fraction        real not null default 0,      -- 0 to 1
  error           text,
  phone_height_m  real not null default 1.35,   -- how high the phone was held: gives the map its scale
  device          jsonb not null default '{}',
  clips           jsonb not null default '[]',  -- a filmed scan's clips: [{"duration_s"}]
  kind            text not null default 'video' check (kind in ('video', 'import')),
  capture_bytes   bigint not null default 0,    -- an imported capture's size
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index if not exists scans_owner on scans (owner, created_at desc);

-- A finished map. `data` is the map.json the game plays on (docs/protocols.md, section 3).
create table if not exists maps (
  id          text primary key,
  owner       uuid not null,
  name        text not null,
  status      text not null check (status in ('playable', 'complete')),
  data        jsonb not null,
  files       jsonb not null default '{}',      -- storage paths: map, loc, preview, splat
  scan_id     text,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index if not exists maps_owner on maps (owner, created_at desc);
