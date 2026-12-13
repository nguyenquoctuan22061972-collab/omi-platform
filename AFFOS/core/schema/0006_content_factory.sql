-- AFFOS 0006 — Content Factory workspace/package/job persistence. Additive; no existing table altered.
-- Runtime writes through affos_service after this migration is separately applied and verified.
create table if not exists content_workspaces (
  id text primary key,
  name text not null,
  channel_id text references channels(id) on delete set null,
  market text not null,
  language text not null,
  niche text not null default '',
  brand_voice text not null default '',
  created_by text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists content_packages (
  id text primary key,
  workspace_id text not null references content_workspaces(id) on delete restrict,
  content_id text not null unique references content(id) on delete restrict,
  title text not null,
  idea text not null default '',
  niche text not null default '',
  market text not null,
  language text not null,
  format text not null check (format in ('youtube_long','shorts')),
  target_duration_s integer not null default 0 check (target_duration_s between 0 and 3600),
  status text not null default 'idea',
  version integer not null default 1 check (version > 0),
  script text not null default '',
  production_package jsonb not null default '{}'::jsonb,
  qa_report jsonb not null default '{}'::jsonb,
  approval jsonb not null default '{}'::jsonb,
  provenance jsonb not null default '{}'::jsonb,
  created_by text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists content_jobs (
  id text primary key,
  package_id text not null references content_packages(id) on delete restrict,
  kind text not null,
  status text not null,
  payload jsonb not null default '{}'::jsonb,
  result jsonb not null default '{}'::jsonb,
  attempts integer not null default 0 check (attempts >= 0),
  idempotency_key text,
  request_hash text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists ix_content_workspaces_owner on content_workspaces(created_by);
create index if not exists ix_content_packages_workspace_updated on content_packages(workspace_id, updated_at desc);
create index if not exists ix_content_jobs_package_created on content_jobs(package_id, created_at desc);
create unique index if not exists ux_content_jobs_idempotency on content_jobs(idempotency_key)
  where idempotency_key is not null;

alter table content_workspaces enable row level security;
alter table content_packages enable row level security;
alter table content_jobs enable row level security;

-- The API enforces JWT/RBAC and workspace ownership. The least-privilege runtime role gets only
-- SELECT/INSERT/UPDATE; direct authenticated-user access is intentionally not granted here.
grant select, insert, update on content to affos_service;
grant select, insert, update on content_workspaces, content_packages, content_jobs to affos_service;

drop policy if exists content_service_ins on content;
create policy content_service_ins on content for insert to affos_service with check (true);
drop policy if exists content_service_upd on content;
create policy content_service_upd on content for update to affos_service using (true) with check (true);

drop policy if exists content_workspaces_service_all on content_workspaces;
create policy content_workspaces_service_all on content_workspaces for all to affos_service
  using (true) with check (true);
drop policy if exists content_packages_service_all on content_packages;
create policy content_packages_service_all on content_packages for all to affos_service
  using (true) with check (true);
drop policy if exists content_jobs_service_all on content_jobs;
create policy content_jobs_service_all on content_jobs for all to affos_service
  using (true) with check (true);
