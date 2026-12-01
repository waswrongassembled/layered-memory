-- Beispiel 7: Lesen während einer Welle (ADR-0019, schema/012).
-- wave_status meldet offene Arbeit; release_if_settled legt nur bei
-- Leerlauf und nur nach Änderungen ein Release an; lm_reader darf
-- wave_status() nur für den eigenen Scope aufrufen (schema/013), sieht
-- aber keine Jobs.

\echo '== Stammdaten für Beispiel 7'
insert into terms (id, parent_id, label) values ('t7', null, 'Testbegriff Beispiel 7');
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0007-0000000000d1', 't7_value', '1', 'computation');

create function pg_temp.obs(p_id text) returns void language sql as $$
    insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by)
    values (p_id::uuid, '00000000-0000-0000-0000-000000000001', 'measurement', 't7',
            '{"v": 1}', 'l:7', '00000000-0000-0000-0000-0000000000a1')
$$;
create function pg_temp.settle() returns void language sql as $$
    update outbox_events set processed_at = now() where processed_at is null;
    update jobs set status = 'done' where status in ('queued', 'running');
$$;
create function pg_temp.rec(p_val int, p_obs text) returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', 't7', 'E7', '{}',
        '00000000-0000-0000-0007-0000000000d1', jsonb_build_object('v', p_val), 1, 'deterministic',
        jsonb_build_array(jsonb_build_object('kind','observation','id',p_obs)))
$$;

select pg_temp.obs('00000000-0000-0000-0007-00000000b001');
select pg_temp.rec(1, '00000000-0000-0000-0007-00000000b001') as v1 \gset
select pg_temp.settle();

\echo '== Leerlauf: Release angelegt, zweiter Aufruf ohne Änderung legt keins an'
select release_if_settled('00000000-0000-0000-0000-000000000001',
                          '00000000-0000-0000-0000-0000000000a1') as r1 \gset
do $$ begin
    assert (wave_status('00000000-0000-0000-0000-000000000001')->>'wave_open')::boolean = false;
    assert release_if_settled('00000000-0000-0000-0000-000000000001',
                              '00000000-0000-0000-0000-0000000000a1') is null,
        'Release ohne Änderung angelegt';
end $$;
select exists (select 1 from release_members where release_id = :'r1' and claim_version_id = :'v1') as in_r1 \gset
\if :in_r1
\else
  \echo 'FEHLER: aktuelle Version fehlt im Release'
  select 1/0;
\endif

\echo '== Neue Beobachtung: Welle offen, kein Release, Leser sieht nur Zahlen'
select pg_temp.obs('00000000-0000-0000-0007-00000000b002');
do $$ begin
    assert (wave_status('00000000-0000-0000-0000-000000000001')->>'wave_open')::boolean,
        'unverarbeitete Beobachtung nicht als Welle erkannt';
    assert release_if_settled('00000000-0000-0000-0000-000000000001',
                              '00000000-0000-0000-0000-0000000000a1') is null,
        'Release während offener Welle angelegt';
end $$;
set role lm_reader;
select set_config('app.scope', '00000000-0000-0000-0000-000000000003', false);
do $$ begin
    assert (wave_status()->>'wave_open')::boolean,
        'Leser im Projekt-Scope sieht Welle im public-Scope nicht';
    begin
        perform wave_status('00000000-0000-0000-0000-000000000003');
        assert false, 'lm_reader darf wave_status für beliebige Scopes abfragen';
    exception when insufficient_privilege then null;
    end;
    begin
        perform count(*) from jobs;
        assert false, 'lm_reader darf jobs lesen';
    exception when insufficient_privilege then null;
    end;
end $$;
reset role;

\echo '== Welle fertig: neues Release mit neuer Version, alte nicht mehr Mitglied'
select pg_temp.rec(2, '00000000-0000-0000-0007-00000000b002') as v2 \gset
select pg_temp.settle();
select release_if_settled('00000000-0000-0000-0000-000000000001',
                          '00000000-0000-0000-0000-0000000000a1') as r2 \gset
select (select count(*) from release_members where release_id = :'r2' and claim_version_id = :'v2') = 1
   and (select count(*) from release_members where release_id = :'r2' and claim_version_id = :'v1') = 0
   and (select count(*) from release_members where release_id = :'r1' and claim_version_id = :'v1') = 1
   as r2_ok \gset
\if :r2_ok
\else
  \echo 'FEHLER: Release nach der Welle falsch'
  select 1/0;
\endif

\echo '== Beispiel 7 bestanden'
