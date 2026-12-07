-- Example 12: relevance of cited evidence (weakness 1, schema/025, ADR-0027).
-- Testbed plan test case: a proposal with real but unsuitable evidence
-- must be rejected.

\echo '== Setup for example 12'
insert into terms (id, parent_id, label) values
    ('t12', null, 'Test terms example 12'),
    ('t12.paper', 't12', 'Paper'),
    ('t12.finding', 't12', 'Finding');
insert into term_contracts (term_id, evidence_check) values ('t12.finding', true);
insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0012-0000000000a1', 'model', 'proposer-12'),
    ('00000000-0000-0000-0012-0000000000a2', 'model', 'careless-proposer-12');
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0012-0000000000d1', 't12_accept', '1', 'proposal'),
    ('00000000-0000-0000-0012-0000000000d2', 't12_checker', '1', 'rule');

insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
    ('00000000-0000-0000-0012-000000000001', '00000000-0000-0000-0000-000000000001', 'source', 't12.paper',
     '{"entity": "p1", "abstract": "Activation of SIRT1 reduced infarct size after reperfusion."}',
     'lab:a', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0012-000000000002', '00000000-0000-0000-0000-000000000001', 'source', 't12.paper',
     '{"entity": "p2", "abstract": "SIRT1  overexpression   protected cardiomyocytes from I/R injury."}',
     'lab:b', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0012-000000000003', '00000000-0000-0000-0000-000000000001', 'source', 't12.paper',
     '{"entity": "p3", "abstract": "NLRP3 inhibition reduced inflammation after reperfusion."}',
     'lab:c', '00000000-0000-0000-0000-0000000000a1');

create function pg_temp.ev(p_obs text, p_quote text) returns jsonb language sql as $$
    select jsonb_build_object('kind','observation','id',p_obs,'role','supports',
                              'locator', jsonb_build_object('path', '["abstract"]'::jsonb, 'quote', p_quote))
$$;
create function pg_temp.propose(p_id text, p_actor text, p_evidence jsonb) returns uuid language sql as $$
    insert into proposals (id, scope_id, proposed_by, term_id, subject, value, evidence)
    values (p_id::uuid, '00000000-0000-0000-0000-000000000001', p_actor::uuid, 't12.finding', 'SIRT1',
            '{"role": "protective"}', p_evidence)
    returning id
$$;
create function pg_temp.verdict(p_id text, p_index int, p_verdict text) returns void language sql as $$
    insert into evidence_verdicts (proposal_id, evidence_index, checker_id, verdict)
    values (p_id::uuid, p_index, '00000000-0000-0000-0012-0000000000d2', p_verdict)
$$;
create function pg_temp.evaluate(p_id text) returns text language sql as $$
    select evaluate_proposal(p_id::uuid, '00000000-0000-0000-0012-0000000000d1')
$$;

\echo '== Located, checked, two lineages: accepted'
select pg_temp.propose('00000000-0000-0000-0012-00000000c001', '00000000-0000-0000-0012-0000000000a1',
    jsonb_build_array(pg_temp.ev('00000000-0000-0000-0012-000000000001', 'activation of SIRT1 reduced infarct size'),
                      pg_temp.ev('00000000-0000-0000-0012-000000000002', 'SIRT1 overexpression protected')));
select pg_temp.verdict('00000000-0000-0000-0012-00000000c001', 0, 'supports'),
       pg_temp.verdict('00000000-0000-0000-0012-00000000c001', 1, 'supports');
do $$ begin assert pg_temp.evaluate('00000000-0000-0000-0012-00000000c001') = 'accepted'; end $$;

\echo '== Real but unsuitable evidence (paper about NLRP3): rejected'
select pg_temp.propose('00000000-0000-0000-0012-00000000c002', '00000000-0000-0000-0012-0000000000a1',
    jsonb_build_array(pg_temp.ev('00000000-0000-0000-0012-000000000001', 'reduced infarct size'),
                      pg_temp.ev('00000000-0000-0000-0012-000000000003', 'reduced inflammation after reperfusion')));
select pg_temp.verdict('00000000-0000-0000-0012-00000000c002', 0, 'supports'),
       pg_temp.verdict('00000000-0000-0000-0012-00000000c002', 1, 'not_supports');
do $$ begin
    assert pg_temp.evaluate('00000000-0000-0000-0012-00000000c002') = 'rejected';
    assert (select check_results @> '[{"check":"evidence_supports","ok":false,"index":1}]'
              from proposals where id = '00000000-0000-0000-0012-00000000c002');
end $$;

\echo '== Quote not in the cited field: rejected'
select pg_temp.propose('00000000-0000-0000-0012-00000000c003', '00000000-0000-0000-0012-0000000000a1',
    jsonb_build_array(pg_temp.ev('00000000-0000-0000-0012-000000000003', 'SIRT1 reduced infarct size'),
                      pg_temp.ev('00000000-0000-0000-0012-000000000002', 'SIRT1 overexpression')));
do $$ begin assert pg_temp.evaluate('00000000-0000-0000-0012-00000000c003') = 'rejected'; end $$;

\echo '== Located but not yet checked: review'
select pg_temp.propose('00000000-0000-0000-0012-00000000c004', '00000000-0000-0000-0012-0000000000a1',
    jsonb_build_array(pg_temp.ev('00000000-0000-0000-0012-000000000001', 'Activation of SIRT1'),
                      pg_temp.ev('00000000-0000-0000-0012-000000000002', 'protected cardiomyocytes')));
do $$ begin
    assert pg_temp.evaluate('00000000-0000-0000-0012-00000000c004') = 'needs_review';
    assert (select details->>'reason' from review_items
             where proposal_id = '00000000-0000-0000-0012-00000000c004') = 'evidence_unchecked';
end $$;

\echo '== Proposer with a high error rate: always review'
insert into proposals (scope_id, proposed_by, term_id, subject, value, status, decided_at)
select '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0012-0000000000a2', 't12.finding',
       'X' || g, '{}', case when g <= 2 then 'rejected' else 'accepted' end, now()
  from generate_series(1, 5) g;
select pg_temp.propose('00000000-0000-0000-0012-00000000c005', '00000000-0000-0000-0012-0000000000a2',
    jsonb_build_array(pg_temp.ev('00000000-0000-0000-0012-000000000001', 'Activation of SIRT1'),
                      pg_temp.ev('00000000-0000-0000-0012-000000000002', 'protected cardiomyocytes')));
select pg_temp.verdict('00000000-0000-0000-0012-00000000c005', 0, 'supports'),
       pg_temp.verdict('00000000-0000-0000-0012-00000000c005', 1, 'supports');
do $$ begin
    assert (select error_rate from proposer_error_rate
             where proposed_by = '00000000-0000-0000-0012-0000000000a2') = 0.4;
    assert pg_temp.evaluate('00000000-0000-0000-0012-00000000c005') = 'needs_review';
end $$;

\echo '== Example 12 passed'
