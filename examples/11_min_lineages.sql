-- Example 11: lineage gate per term (schema/023, 024, ADR-0026).
-- A finding supported by two lineages has no review item; when one of
-- them is retracted and the finding is recomputed, it falls into the
-- review queue as `evidence_needed`. Contradicting lineages do not count.
-- A finding that starts with one lineage is not gated (schema/024).

\echo '== Setup for example 11'
insert into terms (id, parent_id, label) values
    ('t11', null, 'Test terms example 11'),
    ('t11.paper', 't11', 'Paper'),
    ('t11.claim', 't11', 'Paper claim'),
    ('t11.finding', 't11', 'Finding');
insert into term_contracts (term_id, min_lineages) values ('t11.finding', 2);
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0011-0000000000d1', 't11_claim', '1', 'model'),
    ('00000000-0000-0000-0011-0000000000d2', 't11_finding', '1', 'computation');

insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
    ('00000000-0000-0000-0011-000000000001', '00000000-0000-0000-0000-000000000001', 'source', 't11.paper',
     '{"entity": "p1"}', 'lab:a', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0011-000000000002', '00000000-0000-0000-0000-000000000001', 'source', 't11.paper',
     '{"entity": "p2"}', 'lab:b', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0011-000000000003', '00000000-0000-0000-0000-000000000001', 'source', 't11.paper',
     '{"entity": "p3"}', 'lab:c', '00000000-0000-0000-0000-0000000000a1');

create function pg_temp.claim(p_subject text, p_obs text) returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', 't11.claim', p_subject, '{}',
                                '00000000-0000-0000-0011-0000000000d1', '{"role": "protective"}', 0.8, 'raw',
                                jsonb_build_array(jsonb_build_object('kind','observation','id',p_obs)))
$$;
create function pg_temp.finding(p_inputs jsonb) returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', 't11.finding', 'X', '{}',
                                '00000000-0000-0000-0011-0000000000d2', '{"role": "protective"}', 1,
                                'deterministic', p_inputs)
$$;
create function pg_temp.open_items() returns bigint language sql as $$
    select count(*) from review_items r join claims c on c.id = r.claim_id
     where c.term_id = 't11.finding' and r.kind = 'evidence_needed' and r.status = 'open'
$$;

create temp table t11 (k text primary key, id uuid);
insert into t11 values
    ('c1', pg_temp.claim('p1', '00000000-0000-0000-0011-000000000001')),
    ('c2', pg_temp.claim('p2', '00000000-0000-0000-0011-000000000002')),
    ('c3', pg_temp.claim('p3', '00000000-0000-0000-0011-000000000003'));

\echo '== Two supporting lineages: no review item'
insert into t11 values ('f1', pg_temp.finding(jsonb_build_array(
    jsonb_build_object('kind','claim_version','id',(select id from t11 where k='c1')),
    jsonb_build_object('kind','claim_version','id',(select id from t11 where k='c2'),'role','supports'))));
do $$ begin
    assert supporting_lineages((select id from t11 where k = 'f1')) = 2;
    assert pg_temp.open_items() = 0, 'review item with two lineages';
end $$;

\echo '== Retraction of p2: one lineage plus a contradiction -> evidence_needed'
insert into observations (scope_id, kind, payload, lineage_key, recorded_by, supersedes_observation_id)
values ('00000000-0000-0000-0000-000000000001', 'retraction', '{"reason": "retracted"}', 'lab:b',
        '00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0011-000000000002');
insert into t11 values ('f2', pg_temp.finding(jsonb_build_array(
    jsonb_build_object('kind','claim_version','id',(select id from t11 where k='c1')),
    jsonb_build_object('kind','claim_version','id',(select id from t11 where k='c3'),'role','contradicts'))));
do $$ begin
    assert supporting_lineages((select id from t11 where k = 'f2')) = 1,
        'contradicting lineage counted as support';
    assert pg_temp.open_items() = 1, 'no evidence_needed item after losing a lineage';
end $$;

\echo '== New finding with a single lineage: no review item'
do $$ begin
    perform record_claim_version('00000000-0000-0000-0000-000000000001', 't11.finding', 'Y', '{}',
                                 '00000000-0000-0000-0011-0000000000d2', '{"role": "harmful"}', 1,
                                 'deterministic', jsonb_build_array(jsonb_build_object(
                                     'kind','claim_version','id',(select id from t11 where k='c3'))));
end $$;
do $$ begin
    assert not exists (select 1 from review_items r join claims c on c.id = r.claim_id
                        where c.term_id = 't11.finding' and c.subject = 'Y'),
        'single-lineage finding gated on creation';
    assert pg_temp.open_items() = 1;
end $$;

\echo '== Terms without a minimum are not gated'
do $$ begin
    assert not exists (select 1 from review_items r join claims c on c.id = r.claim_id
                        where c.term_id = 't11.claim' and r.kind = 'evidence_needed');
end $$;

\echo '== Example 11 passed'
