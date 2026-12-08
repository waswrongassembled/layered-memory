-- Domain 4 (roadmap M11): dependency security of Composer and npm projects.
-- Loaded after schema/*.sql (make deps-db, make pool-db). ADR-0031.
--
--   L0  dep.advisory  OSV record (Packagist, npm) in public; a changed record
--                     supersedes the previous observation, a withdrawn or
--                     removed one is a retraction
--   L0  dep.lockfile  resolved packages of one lockfile of one project at one
--                     commit, in the project's scope (never public)
--   L1  dep.exposure  advisories reaching the locked versions of one
--                     lockfile, in the project's scope

insert into scopes (id, kind, name)
values ('00000000-0000-0000-0000-000000000001', 'public', 'public')
on conflict (id) do nothing;

insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0001-000000000021', 'service', 'deps-advisory-sync'),
    ('00000000-0000-0000-0001-000000000022', 'service', 'deps-lockfile-fetch'),
    ('00000000-0000-0000-0001-000000000003', 'service', 'testbed-worker')
on conflict (id) do nothing;

insert into terms (id, parent_id, label, unit) values
    ('dep',          null,  'Software dependency (Composer, npm)',                  null),
    ('dep.advisory', 'dep', 'Advisory version (OSV record, Packagist or npm)',      null),
    ('dep.lockfile', 'dep', 'Resolved packages of a project lockfile at a commit',  null),
    ('dep.exposure', 'dep', 'Advisories reaching the locked versions of a lockfile', null)
on conflict (id) do nothing;

create index if not exists observations_term_entity
    on observations (term_id, (payload->>'entity'));
create index if not exists observations_dep_packages
    on observations using gin ((payload->'packages'))
    where term_id in ('dep.advisory', 'dep.lockfile');
