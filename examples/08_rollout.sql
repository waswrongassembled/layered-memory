-- Beispiel 8: Rollout über den Bestand (open-questions #22, schema/014).

\echo '== Stammdaten für Beispiel 8'
insert into terms (id, parent_id, label) values ('t8', null, 'Testbegriff Beispiel 8');
insert into derivers (id, name, version, kind, status) values
    ('00000000-0000-0000-0008-0000000000d1', 't8_value', '1', 'computation', 'active'),
    ('00000000-0000-0000-0008-0000000000d2', 't8_value', '2', 'computation', 'shadow');
insert into subscriptions (deriver_id, on_event, term_id) values
    ('00000000-0000-0000-0008-0000000000d2', 'observation', 't8');

create function pg_temp.obs(p_id text, p_supersedes text default null) returns void language sql as $$
    insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by,
                              supersedes_observation_id)
    values (p_id::uuid, '00000000-0000-0000-0000-000000000001', 'measurement', 't8',
            '{"v": 1}', 'l:8', '00000000-0000-0000-0000-0000000000a1', p_supersedes::uuid)
$$;
select pg_temp.obs('00000000-0000-0000-0008-00000000b001');
select pg_temp.obs('00000000-0000-0000-0008-00000000b002');
select pg_temp.obs('00000000-0000-0000-0008-00000000b003', '00000000-0000-0000-0008-00000000b002');

\echo '== Rollout: ein Job je aktueller Beobachtung, überholte nicht, nachrangig'
select enqueue_rollout('00000000-0000-0000-0008-0000000000d2',
                       '00000000-0000-0000-0000-000000000001') as n \gset
do $$ begin
    assert (select count(*) from jobs where deriver_id = '00000000-0000-0000-0008-0000000000d2'
              and reason = 'rollout' and depth = 1000) = 2, 'falsche Rollout-Jobs';
    assert not exists (select 1 from jobs where reason = 'rollout'
                        and trigger_ref = '00000000-0000-0000-0008-00000000b002'),
        'überholte Beobachtung ausgerollt';
end $$;

\echo '== Freischalten: Schatten aktiv, alte Version stillgelegt, nur Schatten erlaubt'
select promote_deriver('00000000-0000-0000-0008-0000000000d2');
do $$ begin
    assert (select status from derivers where id = '00000000-0000-0000-0008-0000000000d1') = 'retired';
    assert (select status from derivers where id = '00000000-0000-0000-0008-0000000000d2') = 'active';
    begin
        perform promote_deriver('00000000-0000-0000-0008-0000000000d2');
        assert false, 'aktive Version erneut freigeschaltet';
    exception when raise_exception then null;
    end;
    begin
        perform enqueue_rollout('00000000-0000-0000-0008-0000000000d1',
                                '00000000-0000-0000-0000-000000000001');
        assert false, 'stillgelegter Ableiter ausgerollt';
    exception when raise_exception then null;
    end;
end $$;

\echo '== Beispiel 8 bestanden'
