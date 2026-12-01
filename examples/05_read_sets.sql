-- Beispiel 5: Read-Sets und betroffene Episoden (Schwachstelle 6, M4).
-- Agent liest Aussage, schreibt Episode; Änderung oder Rückzug der Aussage
-- markiert die Episode als betroffen, eine gleichwertige Version nicht.

\echo '== Stammdaten für Beispiel 5'
insert into terms (id, parent_id, label) values ('t5', null, 'Testbegriff Beispiel 5');
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0005-0000000000d1', 't5_value', '1', 'computation');

create function pg_temp.obs(p_id text, p_val int, p_supersedes text default null)
returns void language sql as $$
    insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by,
                              supersedes_observation_id)
    values (p_id::uuid, '00000000-0000-0000-0000-000000000001', 'measurement', 't5',
            jsonb_build_object('v', p_val), 'l:5', '00000000-0000-0000-0000-0000000000a1',
            p_supersedes::uuid)
$$;
create function pg_temp.rec(p_val int, p_obs text) returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', 't5', 'r:E', '{}',
        '00000000-0000-0000-0005-0000000000d1', jsonb_build_object('v', p_val), 1, 'deterministic',
        jsonb_build_array(jsonb_build_object('kind','observation','id',p_obs)))
$$;

select pg_temp.obs('00000000-0000-0000-0005-00000000b001', 1);
select pg_temp.rec(1, '00000000-0000-0000-0005-00000000b001') as v1 \gset

\echo '== Sitzung liest v1, Episode übernimmt das Read-Set'
insert into mcp_sessions (id, scope_id, actor_id) values
    ('00000000-0000-0000-0005-0000000000e1', '00000000-0000-0000-0000-000000000003',
     '00000000-0000-0000-0000-0000000000a1');
insert into session_reads (session_id, claim_version_id)
values ('00000000-0000-0000-0005-0000000000e1', :'v1');
select record_episode('00000000-0000-0000-0005-0000000000e1', '{"task":"t","result":"ok"}') as ep \gset
select count(*) = 1 as read_edge from episode_reads where episode_observation_id = :'ep' \gset
\if :read_edge
\else
  \echo 'FEHLER: Episode ohne Read-Set-Kante'
  select 1/0;
\endif

select count(*) = 0 as cleared from session_reads where session_id = '00000000-0000-0000-0005-0000000000e1' \gset
\if :cleared
\else
  \echo 'FEHLER: Read-Set nach Episode nicht geleert'
  select 1/0;
\endif

\echo '== Gleichwertige Neuberechnung (gleicher Wert) betrifft die Episode nicht'
select pg_temp.obs('00000000-0000-0000-0005-00000000b002', 1, '00000000-0000-0000-0005-00000000b001');
select pg_temp.rec(1, '00000000-0000-0000-0005-00000000b002') as v2 \gset
do $$ begin
    assert (select count(*) from episode_impacts) = 0, 'gleichwertige Version als Änderung gemeldet';
end $$;

\echo '== Geänderter Wert (nach gleichwertiger Zwischenversion) betrifft die Episode'
select pg_temp.obs('00000000-0000-0000-0005-00000000b003', 7, '00000000-0000-0000-0005-00000000b002');
select pg_temp.rec(7, '00000000-0000-0000-0005-00000000b003') as v3 \gset
select count(*) = 1 as changed from episode_impacts
 where episode_observation_id = :'ep' and read_claim_version_id = :'v1'
   and new_claim_version_id = :'v3' and kind = 'changed' \gset
\if :changed
\else
  \echo 'FEHLER: Änderung über gleichwertige Kette nicht erkannt'
  select 1/0;
\endif

\echo '== Rückzug betrifft Episoden, die die zurückgezogene Version gelesen haben'
insert into session_reads (session_id, claim_version_id)
values ('00000000-0000-0000-0005-0000000000e1', :'v3');
select record_episode('00000000-0000-0000-0005-0000000000e1', '{"task":"t2"}') as ep2 \gset
select retract_claim((select claim_id from claim_versions where id = :'v3'),
                     '00000000-0000-0000-0005-0000000000d1',
                     jsonb_build_array(jsonb_build_object('kind','observation',
                                       'id','00000000-0000-0000-0005-00000000b003'))) as v4 \gset
select count(*) = 1 as retracted from episode_impacts
 where episode_observation_id = :'ep2' and kind = 'retracted' and new_claim_version_id = :'v4' \gset
\if :retracted
\else
  \echo 'FEHLER: Rückzug nicht als Betroffenheit gemeldet'
  select 1/0;
\endif

\echo '== Scope-Regel: Episode im public-Scope darf keine Projektaussage lesen'
do $$
declare v_proj uuid;
begin
    select cv.id into v_proj from claim_versions cv
     where cv.scope_id = '00000000-0000-0000-0000-000000000003' limit 1;
    if v_proj is null then
        raise notice 'keine Projektaussage vorhanden, Test übersprungen';
        return;
    end if;
    insert into mcp_sessions (id, scope_id, actor_id) values
        ('00000000-0000-0000-0005-0000000000e2', '00000000-0000-0000-0000-000000000001',
         '00000000-0000-0000-0000-0000000000a1');
    insert into session_reads values ('00000000-0000-0000-0005-0000000000e2', v_proj, now());
    begin
        perform record_episode('00000000-0000-0000-0005-0000000000e2', '{"task":"x"}');
        assert false, 'Kante über Scope-Grenze erlaubt';
    exception when raise_exception then null;
    end;
end $$;

\echo '== Beispiel 5 bestanden'
