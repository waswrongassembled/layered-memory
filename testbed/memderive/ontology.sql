-- Testbed MemDerive / DeriveMem (roadmap M9, ADR-0029): master data and
-- ontology. Loaded after schema/*.sql into lm_memderive.

insert into scopes (id, kind, name)
values ('00000000-0000-0000-0000-000000000001', 'public', 'public')
on conflict (id) do nothing;

insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0001-000000000013', 'service', 'testbed-memderive-import'),
    ('00000000-0000-0000-0001-000000000003', 'service', 'testbed-worker')
on conflict (id) do nothing;

insert into terms (id, parent_id, label, unit) values
    ('md',       null, 'MemDerive activity log',                          null),
    ('md.event', 'md', 'Log entry (synthetic, natural language)',         null),
    ('md.facts', 'md', 'Typed facts of a session, extracted by a model',  null),
    ('md.state', 'md', 'Current value of a subject attribute',            null)
on conflict (id) do nothing;

create index if not exists observations_md_session
    on observations ((payload->>'world'), (payload->>'session')) where term_id = 'md.event';
create index if not exists claim_versions_md_keys
    on claim_versions using gin ((value->'keys'));
create index if not exists claims_term_subject
    on claims (term_id, subject);
