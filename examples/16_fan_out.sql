-- Example 16: fan-out of a public change into descendant scopes (schema/030,
-- ADR-0031). Scopes from example 02: public <- org:demo <- project:A / B.
-- A subscription with fan_out creates one job per descendant scope, so a
-- deriver can recompute project claims under the project's own scope.

\echo '== Fan-out: one job in the event scope plus one per descendant scope'
insert into terms (id, parent_id, label, unit) values
    ('demo16',          null,     'Example 16',          null),
    ('demo16.advisory', 'demo16', 'Public advisory',     null),
    ('demo16.note',     'demo16', 'Public note',         null);
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0000-0000000016d1', 'demo16_exposure', '1', 'computation'),
    ('00000000-0000-0000-0000-0000000016d2', 'demo16_plain', '1', 'computation');
insert into subscriptions (deriver_id, on_event, term_id, include_subterms, fan_out) values
    ('00000000-0000-0000-0000-0000000016d1', 'observation', 'demo16.advisory', false, true),
    ('00000000-0000-0000-0000-0000000016d2', 'observation', 'demo16.note', false, false);

do $$
declare n int;
begin
    perform route_outbox(10000);  -- drain earlier examples
    insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
        ('00000000-0000-0000-0000-00000000160a', '00000000-0000-0000-0000-000000000001', 'source',
         'demo16.advisory', '{"entity":"ADV-1"}', 'src:demo', '00000000-0000-0000-0000-0000000000a1'),
        ('00000000-0000-0000-0000-00000000160b', '00000000-0000-0000-0000-000000000001', 'source',
         'demo16.note', '{"entity":"N-1"}', 'src:demo', '00000000-0000-0000-0000-0000000000a1');
    perform route_outbox(10000);
    select count(*) into n from jobs where deriver_id = '00000000-0000-0000-0000-0000000016d1'
                                       and trigger_ref = '00000000-0000-0000-0000-00000000160a';
    assert n = 1 + (select count(*) from scope_descendants('00000000-0000-0000-0000-000000000001')),
        format('fan-out jobs: %s', n);
    assert exists (select 1 from jobs where deriver_id = '00000000-0000-0000-0000-0000000016d1'
                                       and scope_id = '00000000-0000-0000-0000-000000000003'), 'no job in project:A';
    select count(*) into n from jobs where deriver_id = '00000000-0000-0000-0000-0000000016d2';
    assert n = 1, format('plain subscription: %s jobs, expected 1', n);
    assert (select scope_id from jobs where deriver_id = '00000000-0000-0000-0000-0000000016d2')
           = '00000000-0000-0000-0000-000000000001', 'plain job not in the event scope';
    update jobs set status = 'done' where deriver_id in ('00000000-0000-0000-0000-0000000016d1',
                                                         '00000000-0000-0000-0000-0000000016d2');
end $$;

\echo '== A change in a project fans out only below that project'
do $$
declare n int;
begin
    insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
        ('00000000-0000-0000-0000-00000000160c', '00000000-0000-0000-0000-000000000003', 'source',
         'demo16.advisory', '{"entity":"ADV-2"}', 'src:demo', '00000000-0000-0000-0000-0000000000a1');
    perform route_outbox(10000);
    select count(*) into n from jobs where trigger_ref = '00000000-0000-0000-0000-00000000160c';
    assert n = 1 + (select count(*) from scope_descendants('00000000-0000-0000-0000-000000000003')), n;
    assert not exists (select 1 from jobs where trigger_ref = '00000000-0000-0000-0000-00000000160c'
                                            and scope_id = '00000000-0000-0000-0000-000000000004'),
        'fan-out reached a sibling project';
    update jobs set status = 'done' where trigger_ref = '00000000-0000-0000-0000-00000000160c';
end $$;
