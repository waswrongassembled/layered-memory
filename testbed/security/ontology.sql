-- Testbed domain 2 (software security, PyPI + OSV): master data and ontology.
-- Loaded after schema/*.sql into the security database (make security-db).
-- ADR-0023.

insert into scopes (id, kind, name)
values ('00000000-0000-0000-0000-000000000001', 'public', 'public')
on conflict (id) do nothing;

insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0001-000000000011', 'service', 'testbed-security-import'),
    ('00000000-0000-0000-0001-000000000003', 'service', 'testbed-worker')
on conflict (id) do nothing;

insert into terms (id, parent_id, label, unit) values
    ('pkg',              null,   'Software package',                                null),
    ('pkg.release',      'pkg',  'Release with declared dependencies',              null),
    ('vuln',             null,   'Vulnerability',                                   null),
    ('vuln.advisory',    'vuln', 'Advisory version (OSV record)',                   null),
    ('pkg.affected',     'pkg',  'Release directly affected by a vulnerability',    null),
    ('pkg.resolved',     'pkg',  'Resolved direct dependencies of a release',       null),
    ('pkg.vulnerable',   'pkg',  'Vulnerabilities reached through dependencies',    null),
    ('pkg.safe_upgrade', 'pkg',  'Smallest version above all high-risk versions',   null)
on conflict (id) do nothing;

-- Lookups of the derivers (testbed/security/derive.py)
create index if not exists observations_term_entity
    on observations (term_id, (payload->>'entity'));
create index if not exists observations_release_package
    on observations ((payload->>'package')) where term_id = 'pkg.release';
create index if not exists observations_advisory_packages
    on observations using gin ((payload->'packages')) where term_id = 'vuln.advisory';
create index if not exists claim_versions_deps
    on claim_versions using gin ((value->'deps'));
create index if not exists claims_term_subject
    on claims (term_id, subject);
