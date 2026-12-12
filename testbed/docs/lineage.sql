-- Prototype (ADR-0033): stable document IDs as an append-only lineage table.
-- Loaded after testbed/docs/ontology.sql. A grouping claim is a pure function
-- of L0 and anchors document IDs on regions; a stable ID depends on the
-- history of groupings, so it lives here, written by testbed/docs/lineage.py
-- after each new grouping version.
--
-- Rows hold identifiers only (stable ID, grouping version, region IDs =
-- batch + position + region), no page content: the same class of data as
-- claim_inputs edges, which also survive a purge (ADR-0017).

create table if not exists doc_lineage (
    id                  bigserial primary key,
    scope_id            uuid not null references scopes(id),
    subject             text not null,      -- grouping subject: batch or batch@window
    grouping_version_id uuid not null references claim_versions(id),
    stable_id           uuid not null,
    event               text not null check (event in ('new', 'kept', 'split', 'merged', 'retired', 'revived')),
    from_ids            uuid[] not null default '{}',  -- kept/split/revived: old IDs it overlaps
    into_ids            uuid[] not null default '{}',  -- merged: IDs that took over its regions
    regions             text[] not null default '{}',  -- membership after this event
    recorded_at         timestamptz not null default now(),
    unique (grouping_version_id, stable_id)
);

-- one row per processed grouping version, also when no document changed
create table if not exists doc_lineage_runs (
    grouping_version_id uuid primary key references claim_versions(id),
    scope_id            uuid not null references scopes(id),
    subject             text not null,
    changed             int not null,
    recorded_at         timestamptz not null default now()
);

create index if not exists doc_lineage_subject on doc_lineage (scope_id, subject, stable_id, id desc);

drop trigger if exists doc_lineage_append_only on doc_lineage;
create trigger doc_lineage_append_only before update or delete on doc_lineage
    for each row execute function forbid_mutation();
drop trigger if exists doc_lineage_runs_append_only on doc_lineage_runs;
create trigger doc_lineage_runs_append_only before update or delete on doc_lineage_runs
    for each row execute function forbid_mutation();

alter table doc_lineage enable row level security;
alter table doc_lineage_runs enable row level security;
drop policy if exists scope_read on doc_lineage;
create policy scope_read on doc_lineage for select to lm_reader using (scope_id in (select visible_scopes()));
drop policy if exists scope_read on doc_lineage_runs;
create policy scope_read on doc_lineage_runs for select to lm_reader using (scope_id in (select visible_scopes()));
grant select on doc_lineage, doc_lineage_runs to lm_reader;

-- live documents of a subject: latest row per stable ID, unless merged or retired
create or replace view doc_lineage_current with (security_invoker = true) as
select scope_id, subject, stable_id, regions, grouping_version_id
  from (select distinct on (scope_id, subject, stable_id) *
          from doc_lineage
         order by scope_id, subject, stable_id, id desc) l
 where event not in ('merged', 'retired');
grant select on doc_lineage_current to lm_reader;
