-- Example 13: independence by disjoint ancestors (weakness 3, schema/026,
-- ADR-0027). Testbed plan test case: ten "labs" on the same dataset count
-- as one lineage.

\echo '== Setup for example 13'
insert into terms (id, parent_id, label) values
    ('t13', null, 'Test terms example 13'),
    ('t13.dataset', 't13', 'Dataset'),
    ('t13.paper', 't13', 'Paper'),
    ('t13.claim', 't13', 'Paper claim'),
    ('t13.finding', 't13', 'Finding');
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0013-0000000000d1', 't13_claim', '1', 'computation'),
    ('00000000-0000-0000-0013-0000000000d2', 't13_finding', '1', 'computation');

-- one shared dataset, ten labs analysing it, three labs with own data
insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
    ('00000000-0000-0000-0013-000000000d00', '00000000-0000-0000-0000-000000000001', 'source', 't13.dataset',
     '{"entity": "cohort-1"}', 'dataset:cohort-1', '00000000-0000-0000-0000-0000000000a1');
insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by)
select ('00000000-0000-0000-0013-0000000000' || lpad(g::text, 2, '0'))::uuid,
       '00000000-0000-0000-0000-000000000001', 'source', 't13.paper',
       jsonb_build_object('entity', 'p' || g), 'lab:' || g, '00000000-0000-0000-0000-0000000000a1'
  from generate_series(1, 13) g;

create temp table t13 (n int primary key, id uuid);
insert into t13
select g, record_claim_version('00000000-0000-0000-0000-000000000001', 't13.claim', 'p' || g, '{}',
          '00000000-0000-0000-0013-0000000000d1', '{"role": "protective"}', 1, 'deterministic',
          case when g <= 10 then jsonb_build_array(
                   jsonb_build_object('kind','observation','id','00000000-0000-0000-0013-0000000000' || lpad(g::text, 2, '0')),
                   jsonb_build_object('kind','observation','id','00000000-0000-0000-0013-000000000d00'))
               else jsonb_build_array(
                   jsonb_build_object('kind','observation','id','00000000-0000-0000-0013-0000000000' || lpad(g::text, 2, '0')))
          end)
  from generate_series(1, 13) g;

create function pg_temp.finding(p_subject text, p_from int, p_to int) returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', 't13.finding', p_subject, '{}',
              '00000000-0000-0000-0013-0000000000d2', '{"role": "protective"}', 1, 'deterministic',
              (select jsonb_agg(jsonb_build_object('kind','claim_version','id',id,
                                                   'role', case when n = p_from then 'derived_from' else 'supports' end)
                                order by n)
                 from t13 where n between p_from and p_to))
$$;

\echo '== Ten labs on one dataset: eleven lineage keys, one independent group'
do $$
declare v uuid := pg_temp.finding('shared', 1, 10);
begin
    assert supporting_lineages(v) = 11, 'lineage keys';
    assert independent_evidence_groups(v) = 1, 'ten labs on one dataset must be one group';
end $$;

\echo '== Three labs with own data: three groups'
do $$
declare v uuid := pg_temp.finding('own', 11, 13);
begin
    assert independent_evidence_groups(v) = 3;
end $$;

\echo '== Mixed: labs 9 and 10 on the dataset plus three own: four groups'
do $$
declare v uuid := pg_temp.finding('mixed', 9, 13);
begin
    assert independent_evidence_groups(v) = 4, 'labs 9 and 10 share the dataset';
end $$;

\echo '== Example 13 passed'
