-- Testbed domain 3 (science with retractions, OpenAlex + Retraction Watch):
-- master data and ontology. Loaded after schema/*.sql into the science
-- database (make science-db). ADR-0026.

insert into scopes (id, kind, name)
values ('00000000-0000-0000-0000-000000000001', 'public', 'public')
on conflict (id) do nothing;

insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0001-000000000012', 'service', 'testbed-science-import'),
    ('00000000-0000-0000-0001-000000000003', 'service', 'testbed-worker')
on conflict (id) do nothing;

insert into terms (id, parent_id, label, unit) values
    ('paper',          null,      'Scientific work',                                     null),
    ('paper.work',     'paper',   'Work with abstract and references (OpenAlex)',        null),
    ('paper.claim',    'paper',   'Core finding and targets extracted by a model',       null),
    ('paper.cites',    'paper',   'Cited works of the set, current or retracted',        null),
    ('paper.basis',    'paper',   'Findings a work rests on through its citations',      null),
    ('finding',        null,      'Finding across works',                                null),
    ('finding.target', 'finding', 'Role of a molecular target in I/R injury',            null)
on conflict (id) do nothing;

-- testbed plan: a supported finding with fewer than two lineages goes to review (schema/023)
insert into term_contracts (term_id, min_lineages) values ('finding.target', 2)
on conflict (term_id) do update set min_lineages = excluded.min_lineages;

-- Lookups of the derivers (testbed/science/derive.py)
create index if not exists observations_term_entity
    on observations (term_id, (payload->>'entity'));
create index if not exists observations_work_references
    on observations using gin ((payload->'references')) where term_id = 'paper.work';
create index if not exists claim_versions_symbols
    on claim_versions using gin ((value->'symbols'));
create index if not exists claim_versions_cites
    on claim_versions using gin ((value->'cites'));
create index if not exists claims_term_subject
    on claims (term_id, subject);
