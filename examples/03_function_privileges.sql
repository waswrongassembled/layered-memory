-- Beispiel 3: Leserolle darf keine schreibenden Funktionen ausführen (Review A1)
-- Setzt Beispiel 1 und 2 voraus.

\echo '== lm_reader aus Projekt B: schreibende Funktionen müssen abgelehnt werden'
set role lm_reader;
set app.scope = '00000000-0000-0000-0000-000000000004';

do $$
declare
    stmt   text;
    failed boolean;
begin
    foreach stmt in array array[
        $s$select invalidate_dependents(p_observation_id => '00000000-0000-0000-0000-00000000b002')$s$,
        $s$select route_outbox()$s$,
        $s$select sample_for_audit(1)$s$,
        $s$select evaluate_proposal('00000000-0000-0000-0000-00000000c003', '00000000-0000-0000-0000-0000000000d3')$s$,
        $s$select create_release('00000000-0000-0000-0000-000000000004', 'x', '00000000-0000-0000-0000-0000000000a3')$s$,
        $s$select record_claim_version('00000000-0000-0000-0000-000000000004', 'agent.procedure', 'x', '{}',
               '00000000-0000-0000-0000-0000000000d4', '{}', 0.5, 'raw',
               '[{"kind":"observation","id":"00000000-0000-0000-0000-00000000b002"}]')$s$
    ] loop
        failed := false;
        begin
            execute stmt;
        exception when insufficient_privilege then
            failed := true;
        end;
        assert failed, format('lm_reader durfte ausführen: %s', stmt);
    end loop;
end $$;

\echo '== lm_reader darf lesende Funktionen nutzen; RLS greift weiter'
do $$ begin
    assert (select count(*) from claims_as_of('00000000-0000-0000-0000-000000000004', now())) > 0;
    assert (select count(*) from claims_as_of('00000000-0000-0000-0000-000000000003', now())
             where subject = 'bauteil:K1') = 0,
        'claims_as_of mit fremdem Scope-Parameter umgeht RLS';
end $$;
reset role;

\echo '== Trigger-Pfad funktioniert weiter: Rückzug als Eigentümer löst Welle aus'
do $$ declare n int; begin
    select count(*) into n from claim_versions where status = 'stale';
    insert into observations (scope_id, kind, payload, lineage_key, recorded_by, supersedes_observation_id)
    values ('00000000-0000-0000-0000-000000000001', 'retraction', '{"reason":"Test A1"}',
            'lab:C/instrument:1', '00000000-0000-0000-0000-0000000000a1',
            '00000000-0000-0000-0000-00000000b003');
    assert (select count(*) from claim_versions where status = 'stale') > n,
        'Rückzug hat keine Invalidierung ausgelöst';
end $$;

\echo '== Beispiel 3 bestanden'
