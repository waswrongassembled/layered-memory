-- Example 15: a proposal cannot probe other scopes (schema/029, ADR-0030).
-- Observations from example 14: x14 in public, project A and project B.

\echo '== Setup for example 15'
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0015-0000000000d1', 'proposal_accept_e15', '1', 'proposal');
insert into term_contracts (term_id, evidence_check) values ('material', true)
    on conflict (term_id) do update set evidence_check = true;

\echo '== Evidence from a sibling scope: rejected before any content check'
do $$
declare
    v_id     uuid;
    v_status text;
    v_checks jsonb;
begin
    insert into proposals (scope_id, proposed_by, term_id, subject, value, evidence)
    values ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-0000000000a1', 'material', 'x14',
            '{"note": "probe"}',
            '[{"kind": "observation", "id": "00000000-0000-0000-0014-000000000003", "role": "supports",
               "locator": {"path": ["note"], "quote": "project B note"}}]')
    returning id into v_id;
    v_status := evaluate_proposal(v_id, '00000000-0000-0000-0015-0000000000d1');
    select check_results into v_checks from proposals where id = v_id;
    assert v_status = 'rejected', v_status;
    assert v_checks @> '[{"check": "evidence_resolvable", "ok": false}]', v_checks;
    assert not (v_checks @> '[{"check": "evidence_located"}]'), 'located checked on foreign evidence: ' || v_checks;
    assert not (v_checks @> '[{"check": "independent_lineages"}]'), 'lineages counted on foreign evidence';
end $$;

\echo '== Visible evidence still gets the full checks'
do $$
declare
    v_id     uuid;
    v_checks jsonb;
begin
    insert into proposals (scope_id, proposed_by, term_id, subject, value, evidence)
    values ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-0000000000a1', 'material', 'x14',
            '{"note": "ok"}',
            '[{"kind": "observation", "id": "00000000-0000-0000-0014-000000000001", "role": "supports",
               "locator": {"path": ["note"], "quote": "public fact"}}]')
    returning id into v_id;
    perform evaluate_proposal(v_id, '00000000-0000-0000-0015-0000000000d1');
    select check_results into v_checks from proposals where id = v_id;
    assert not (v_checks @> '[{"check": "evidence_located", "ok": false}]'), v_checks;
    assert v_checks @> '[{"check": "independent_lineages", "value": 1}]', v_checks;
end $$;

update term_contracts set evidence_check = false where term_id = 'material';

\echo '== Example 15 passed'
