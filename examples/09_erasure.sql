-- Beispiel 9: Löschung je Person mit physischem Entfernen abgeleiteter
-- Inhalte (ADR-0017, schema/015, Review A3).

\echo '== Stammdaten für Beispiel 9: Projekt-Scope, Schlüssel je Person'
insert into terms (id, parent_id, label) values
    ('t9.pref', null, 'Präferenz einer Person'), ('t9.summary', null, 'Zusammenfassung');
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0009-0000000000d1', 't9_pref', '1', 'computation'),
    ('00000000-0000-0000-0009-0000000000d2', 't9_summary', '1', 'computation');
insert into data_keys (id, scope_id, key_ref, subject_ref) values
    ('00000000-0000-0000-0009-0000000000f1', '00000000-0000-0000-0000-000000000003', 'kms:p1', 'person:p1'),
    ('00000000-0000-0000-0009-0000000000f2', '00000000-0000-0000-0000-000000000003', 'kms:p2', 'person:p2');
insert into observations (id, scope_id, kind, term_id, payload_encrypted, data_key_id, lineage_key, recorded_by)
values
    ('00000000-0000-0000-0009-00000000b001', '00000000-0000-0000-0000-000000000003', 'episode', 't9.pref',
     '\x01', '00000000-0000-0000-0009-0000000000f1', 'session:9', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0009-00000000b002', '00000000-0000-0000-0000-000000000003', 'episode', 't9.pref',
     '\x02', '00000000-0000-0000-0009-0000000000f2', 'session:9', '00000000-0000-0000-0000-0000000000a1');

select record_claim_version('00000000-0000-0000-0000-000000000003', 't9.pref', 'person:p1', '{}',
    '00000000-0000-0000-0009-0000000000d1', '{"likes": "tea"}', 1, 'deterministic',
    '[{"kind":"observation","id":"00000000-0000-0000-0009-00000000b001"}]') as p1 \gset
select record_claim_version('00000000-0000-0000-0000-000000000003', 't9.pref', 'person:p2', '{}',
    '00000000-0000-0000-0009-0000000000d1', '{"likes": "coffee"}', 1, 'deterministic',
    '[{"kind":"observation","id":"00000000-0000-0000-0009-00000000b002"}]') as p2 \gset
select record_claim_version('00000000-0000-0000-0000-000000000003', 't9.summary', 'team', '{}',
    '00000000-0000-0000-0009-0000000000d2', '{"text": "p1 tea, p2 coffee"}', 1, 'deterministic',
    jsonb_build_array(jsonb_build_object('kind','claim_version','id',:'p1'),
                      jsonb_build_object('kind','claim_version','id',:'p2'))) as s1 \gset

-- Schattenversion rechnet auch mit p1: shadow_diff und Lauf ohne claim_version
insert into derivers (id, name, version, kind, status) values
    ('00000000-0000-0000-0009-0000000000d3', 't9_pref', '2', 'computation', 'shadow');
select record_claim_version('00000000-0000-0000-0000-000000000003', 't9.pref', 'person:p1', '{}',
    '00000000-0000-0000-0009-0000000000d3', '{"likes": "green tea"}', 1, 'deterministic',
    '[{"kind":"observation","id":"00000000-0000-0000-0009-00000000b001"}]');
-- Schatten ohne Abweichung: Lauf mit Wert, aber kein Prüfeintrag
insert into derivers (id, name, version, kind, status) values
    ('00000000-0000-0000-0009-0000000000d4', 't9_pref', '3', 'computation', 'shadow');
select record_claim_version('00000000-0000-0000-0000-000000000003', 't9.pref', 'person:p1', '{}',
    '00000000-0000-0000-0009-0000000000d4', '{"likes": "tea"}', 1, 'deterministic',
    '[{"kind":"observation","id":"00000000-0000-0000-0009-00000000b001"}]');

\echo '== Antrag: Schlüssel vernichtet, Beobachtung von p1 zurückgezogen, p2 unberührt'
select request_erasure('00000000-0000-0000-0009-0000000000f1', '00000000-0000-0000-0000-0000000000a1') as req \gset
do $$ begin
    assert (select shredded_at is not null from data_keys where id = '00000000-0000-0000-0009-0000000000f1');
    assert (select shredded_at is null from data_keys where id = '00000000-0000-0000-0009-0000000000f2');
    assert not observation_is_current('00000000-0000-0000-0009-00000000b001');
    assert observation_is_current('00000000-0000-0000-0009-00000000b002');
end $$;

\echo '== Vor der Neuberechnung: Entfernen abgelehnt'
do $$ begin
    begin
        perform purge_erasure((select id from erasure_requests limit 1));
        assert false, 'Entfernen vor der Neuberechnung erlaubt';
    exception when raise_exception then null;
    end;
end $$;

\echo '== Neuberechnung (wie der Worker): p1 zurückgezogen, Zusammenfassung ohne p1'
select retract_claim((select claim_id from claim_versions where id = :'p1'),
    '00000000-0000-0000-0009-0000000000d1',
    jsonb_build_array(jsonb_build_object('kind','observation','id',
        (select id from observations where supersedes_observation_id = '00000000-0000-0000-0009-00000000b001'))));
select record_claim_version('00000000-0000-0000-0000-000000000003', 't9.summary', 'team', '{}',
    '00000000-0000-0000-0009-0000000000d2', '{"text": "p2 coffee"}', 1, 'deterministic',
    jsonb_build_array(jsonb_build_object('kind','claim_version','id',:'p2'))) as s2 \gset

\echo '== Entfernen: Inhalte weg, Hülle mit Hash bleibt, p2 und neue Zusammenfassung lesbar'
select purge_erasure(:'req') as purged \gset
select (select count(*) from claim_versions where value::text like '%tea%') = 0
   and (select count(*) from derivation_runs where output::text like '%tea%') = 0
   and (select count(*) from review_items where details::text like '%tea%' or details::text like '%person:p1%') = 0
   and (select count(*) from claims where subject = 'person:p1') = 0
   and (select subject_ref is null from data_keys where id = '00000000-0000-0000-0009-0000000000f1')
   and (select subject_ref = 'person:p2' from data_keys where id = '00000000-0000-0000-0009-0000000000f2')
   and (select value->>'likes' from claim_versions where id = :'p2') = 'coffee'
   and (select value->>'text' from claim_versions where id = :'s2') = 'p2 coffee'
   and (select erasure_request_id = :'req'::uuid and value = '{"erased": true}' from claim_versions where id = :'s1')
   and (select count(*) from claim_inputs where claim_version_id = :'s1') = 2
   and :purged = 3
   and (select count(*) from claim_versions where erased_at is not null) = 3
   as erased_ok \gset
\if :erased_ok
\else
  \echo 'FEHLER: Löschung unvollständig oder zu breit'
  select 1/0;
\endif

\echo '== Beispiel 9 bestanden'
