-- Beispiel 4: Regressionstests für die Kernkorrekturen aus dem Review vom
-- 01.12.2026 (A4, A5, A7, A8, A9, A10, C10). Eigene Begriffe und Ableiter,
-- unabhängig von den Daten aus Beispiel 1–3. Alle im public-Scope.

\echo '== Stammdaten für Beispiel 4'
insert into terms (id, parent_id, label) values
    ('t4', null, 'Testbegriffe Beispiel 4'),
    ('t4.obs', 't4', 'Beobachtung'),
    ('t4.a', 't4', 'A'), ('t4.b', 't4', 'B'), ('t4.c', 't4', 'C');

insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0004-0000000000d1', 't4_value', '1', 'computation'),
    ('00000000-0000-0000-0004-0000000000d2', 't4_value', '2', 'computation');
insert into derivers (id, name, version, kind, reads_provenance) values
    ('00000000-0000-0000-0004-0000000000d3', 't4_lineage', '1', 'computation', true);
update derivers set status = 'shadow' where id = '00000000-0000-0000-0004-0000000000d2';

create function pg_temp.obs(p_id text, p_val int, p_lineage text, p_supersedes text default null)
returns void language sql as $$
    insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by,
                              supersedes_observation_id)
    values (p_id::uuid, '00000000-0000-0000-0000-000000000001', 'measurement', 't4.obs',
            jsonb_build_object('v', p_val), p_lineage, '00000000-0000-0000-0000-0000000000a1',
            p_supersedes::uuid)
$$;

create function pg_temp.rec(p_term text, p_subject text, p_val int, p_inputs jsonb,
                            p_deriver text default '00000000-0000-0000-0004-0000000000d1')
returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', p_term, p_subject, '{}',
                                p_deriver::uuid, jsonb_build_object('v', p_val), 1, 'deterministic',
                                p_inputs)
$$;

create function pg_temp.o(p_id text, p_role text default 'derived_from') returns jsonb
language sql as $$ select jsonb_build_object('kind','observation','id',p_id,'role',p_role) $$;
create function pg_temp.c(p_id uuid, p_role text default 'derived_from') returns jsonb
language sql as $$ select jsonb_build_object('kind','claim_version','id',p_id,'role',p_role) $$;

create function pg_temp.cur(p_subject text) returns claim_versions language sql as $$
    select cv.* from claim_versions cv join claims c on c.id = cv.claim_id
     where c.subject = p_subject and c.term_id like 't4.%'
       and cv.status in ('active','stale','contested')
$$;

\echo '== A5: Raute O → A → B → C und A → C; C bekommt die längste Pfadlänge'
select pg_temp.obs('00000000-0000-0000-0004-00000000b001', 1, 'l:1');
do $$
declare a uuid; b uuid;
begin
    a := pg_temp.rec('t4.a', 'r:A', 1, jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b001')));
    b := pg_temp.rec('t4.b', 'r:B', 2, jsonb_build_array(pg_temp.c(a)));
    perform pg_temp.rec('t4.c', 'r:C', 3, jsonb_build_array(pg_temp.c(a), pg_temp.c(b)));
end $$;
select pg_temp.obs('00000000-0000-0000-0004-00000000b002', 5, 'l:1', '00000000-0000-0000-0004-00000000b001');
do $$
declare dc int; db int;
begin
    select j.depth into db from jobs j join claims c on c.id = j.target_claim_id
     where c.subject = 'r:B' and j.status = 'queued';
    select j.depth into dc from jobs j join claims c on c.id = j.target_claim_id
     where c.subject = 'r:C' and j.status = 'queued';
    assert db = 2 and dc = 3, format('Tiefe B=%s C=%s, erwartet 2 und 3', db, dc);
end $$;

\echo '== C10: Job für C ist erst bereit, wenn A und B nicht mehr stale sind'
do $$
declare n int;
begin
    assert not job_ready((select claim_id from pg_temp.cur('r:C'))), 'C bereit trotz stale Eingaben';
    assert job_ready((select claim_id from pg_temp.cur('r:A'))), 'A nicht bereit';
end $$;

\echo '== A7: Korrektur ohne retraction nimmt die alte Beobachtung aus der Evidenz'
do $$ declare n int; begin
    select supporting_lineages into n from claim_evidence
     where claim_version_id = (pg_temp.cur('r:A')).id;
    assert n = 0, format('überholte Beobachtung zählt noch als Beleg (%s Linien)', n);
end $$;

\echo '== A4: gleicher Wert → gleichwertige Version, Abhängige ohne Ableiter fortschreiben'
-- Neue Beobachtung b002 liefert für A denselben Wert wie zuvor
do $$
declare a_new uuid; b_new uuid; c_new uuid; old_a uuid; runs_before int;
begin
    old_a := (pg_temp.cur('r:A')).id;
    a_new := pg_temp.rec('t4.a', 'r:A', 1, jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b002')));
    assert (select equivalent_to from claim_versions where id = a_new) = old_a,
        'gleicher Wert wurde nicht als gleichwertig erkannt';
    assert can_carry_forward((select claim_id from pg_temp.cur('r:B'))), 'B müsste fortschreibbar sein';
    assert not can_carry_forward((select claim_id from pg_temp.cur('r:C'))),
        'C darf nicht fortgeschrieben werden, solange B stale ist';
    b_new := carry_forward_claim_version((select claim_id from pg_temp.cur('r:B')));
    assert can_carry_forward((select claim_id from pg_temp.cur('r:C'))), 'C müsste jetzt fortschreibbar sein';
    c_new := carry_forward_claim_version((select claim_id from pg_temp.cur('r:C')));
    assert (select count(*) from claim_versions cv join claims c on c.id = cv.claim_id
             where c.term_id like 't4.%' and cv.status = 'stale') = 0, 'es bleiben stale Versionen';
    assert (select carried_forward from derivation_runs dr join claim_versions cv on cv.derivation_run_id = dr.id
             where cv.id = c_new), 'Fortschreibung nicht als solche markiert';
    -- Herkunft zeigt auf die neue Wurzel b002, nicht auf die überholte b001
    assert exists (select 1 from provenance(c_new) where observation_id = '00000000-0000-0000-0004-00000000b002');
    assert not exists (select 1 from provenance(c_new) where observation_id = '00000000-0000-0000-0004-00000000b001');
end $$;

\echo '== A4: geänderter Wert → keine Fortschreibung'
select pg_temp.obs('00000000-0000-0000-0004-00000000b003', 9, 'l:1', '00000000-0000-0000-0004-00000000b002');
do $$ begin
    perform pg_temp.rec('t4.a', 'r:A', 9, jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b003')));
    assert (pg_temp.cur('r:A')).equivalent_to is null, 'geänderter Wert als gleichwertig markiert';
    assert not can_carry_forward((select claim_id from pg_temp.cur('r:B'))), 'B fortschreibbar trotz geändertem A';
end $$;

\echo '== A4: Ableiter, der Herkunft liest, wird nie fortgeschrieben'
select pg_temp.obs('00000000-0000-0000-0004-00000000b010', 7, 'l:2');
do $$ declare p uuid; begin
    p := pg_temp.rec('t4.a', 'r:P', 7, jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b010')));
    perform pg_temp.rec('t4.b', 'r:Q', 1, jsonb_build_array(pg_temp.c(p)), '00000000-0000-0000-0004-0000000000d3');
end $$;
select pg_temp.obs('00000000-0000-0000-0004-00000000b011', 7, 'l:3', '00000000-0000-0000-0004-00000000b010');
do $$ begin
    perform pg_temp.rec('t4.a', 'r:P', 7, jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b011')));
    assert (pg_temp.cur('r:P')).equivalent_to is not null;
    assert not can_carry_forward((select claim_id from pg_temp.cur('r:Q'))),
        'Ableiter mit reads_provenance wurde zur Fortschreibung freigegeben';
end $$;

\echo '== A8: Schatten-Ableiter ändert keine aktive Version, meldet Abweichung'
do $$ declare before uuid; r uuid; begin
    before := (pg_temp.cur('r:P')).id;
    r := pg_temp.rec('t4.a', 'r:P', 8, jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b011')),
                     '00000000-0000-0000-0004-0000000000d2');
    assert r is null, 'Schattenlauf hat eine Version zurückgegeben';
    assert (pg_temp.cur('r:P')).id = before, 'Schattenlauf hat die aktive Version ersetzt';
    assert exists (select 1 from review_items where kind = 'shadow_diff'
                    and details->>'subject' = 'r:P'), 'keine shadow_diff';
end $$;

\echo '== A9: retract_claim zieht zurück, mit Kanten und Welle'
do $$ declare q uuid; r uuid; begin
    r := retract_claim((select claim_id from pg_temp.cur('r:P')), '00000000-0000-0000-0004-0000000000d1',
                       jsonb_build_array(pg_temp.o('00000000-0000-0000-0004-00000000b011')));
    assert (select status from claim_versions where id = r) = 'retracted';
    assert (pg_temp.cur('r:P')).id is null, 'zurückgezogene Aussage hat noch eine aktuelle Version';
    assert exists (select 1 from claim_inputs where claim_version_id = r), 'Rückzug ohne Kanten';
    assert (pg_temp.cur('r:Q')).status = 'stale', 'Abhängiger von zurückgezogener Aussage nicht stale';
end $$;

\echo '== C10: record_claim_version schließt keine fremden Jobs; Lease läuft ab'
do $$ declare j jobs; n int; begin
    select count(*) into n from jobs where status = 'queued' and target_claim_id is not null;
    assert n > 0, 'keine wartenden Jobs für den Lease-Test';
    -- Lease mit negativer Dauer = bereits abgelaufen (now() ist innerhalb
    -- einer Transaktion konstant, Warten hilft hier nicht)
    select * into j from claim_jobs('w1', 1, interval '-1 second');
    assert j.id is not null and j.status = 'running' and j.attempts = 1;
    assert (select id from claim_jobs('w2', 1, interval '5 minutes')) = j.id, 'abgelaufene Lease nicht neu vergeben';
    begin
        perform complete_job(j.id, 'w1');
        assert false, 'w1 durfte fremden Job abschließen';
    exception when raise_exception then null;
    end;
    perform complete_job(j.id, 'w2');
    assert (select status from jobs where id = j.id) = 'done';
end $$;

\echo '== A10: claim_evidence respektiert RLS'
set role lm_reader;
set app.scope = '00000000-0000-0000-0000-000000000004';
do $$ begin
    assert (select count(*) from claim_evidence) = (select count(*) from claim_versions),
        'claim_evidence zeigt Versionen fremder Scopes';
end $$;
reset role;

\echo '== Beispiel 4 bestanden'
