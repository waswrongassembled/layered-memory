-- Example 10: two tolerances in the value contract (schema/018, ADR-0022).
-- Agreement within 1 % (supports), cutoff exact: a 0.5 % change still
-- counts as a change for the cascade.

\echo '== Setup for example 10'
insert into terms (id, parent_id, label) values ('t10', null, 'Test term example 10'),
    ('t10b', null, 'Test term example 10b');
insert into term_contracts (term_id, value_equality, value_path, agreement_tolerance)
values ('t10', 'exact', '{amount}', 0.01);

do $$ begin
    assert values_agree('t10', '{"amount": 1000}', '{"amount": 1005}'), '0.5 % should agree';
    assert not values_agree('t10', '{"amount": 1000}', '{"amount": 1020}'), '2 % should not agree';
    assert not values_equivalent('t10', '{"amount": 1000}', '{"amount": 1005}'),
        'cutoff must stay exact when only agreement tolerance is set';
    assert values_equivalent('t10', '{"amount": 1000}', '{"amount": 1000.0}');
    assert values_agree('no_contract', '{"amount": 1}', '{"amount": 1}');
    assert not values_agree('no_contract', '{"amount": 1}', '{"amount": 1.001}');
    begin
        insert into term_contracts (term_id, agreement_tolerance) values ('t10b', 0.01);
        assert false, 'agreement tolerance without value path accepted';
    exception when check_violation then null;
    end;
end $$;

\echo '== Example 10 passed'
