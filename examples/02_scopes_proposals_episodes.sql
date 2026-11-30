-- Beispiel 2: Scopes, Schreibpfad für Modelle, Episoden → prozedurales Wissen
-- Setzt Beispiel 1 voraus.

\echo '== Scopes: public → org → zwei Projekte'
insert into scopes (id, parent_id, kind, name) values
    ('00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000001', 'org',     'org:demo'),
    ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000002', 'project', 'project:A'),
    ('00000000-0000-0000-0000-000000000004', '00000000-0000-0000-0000-000000000002', 'project', 'project:B');

insert into terms (id, parent_id, label) values
    ('agent',                     null,    'Agentenwissen'),
    ('agent.procedure',           'agent', 'Bewährtes Vorgehen'),
    ('agent.episode',             'agent', 'Episode');

insert into derivers (id, name, version, kind, model_ref) values
    ('00000000-0000-0000-0000-0000000000d3', 'proposal', 'agent-1', 'proposal', 'agent-1'),
    ('00000000-0000-0000-0000-0000000000d4', 'consolidate_episodes', '1', 'model', 'demo-model');

\echo '== Projekt A darf auf öffentliches Wissen aufbauen'
do $$
declare pub uuid; v uuid;
begin
    select cv.id into pub from claim_versions cv join claims c on c.id = cv.claim_id
     where c.subject = 'material:X' and cv.status in ('active','contested');
    v := record_claim_version('00000000-0000-0000-0000-000000000003',
        'material.property.thermal_conductivity', 'bauteil:K1', '{"temperature_K":300}',
        '00000000-0000-0000-0000-0000000000d2', '{"value":399.0,"source":"material:X"}', 0.6, 'raw',
        jsonb_build_array(jsonb_build_object('kind','claim_version','id',pub,'role','derived_from')));
end $$;

\echo '== Öffentliches Wissen darf NICHT von Projekt A abhängen (Fehler erwartet)'
do $$
declare a uuid; failed boolean := false;
begin
    select cv.id into a from claim_versions cv join claims c on c.id = cv.claim_id where c.subject = 'bauteil:K1';
    begin
        perform record_claim_version('00000000-0000-0000-0000-000000000001',
            'material.property.thermal_conductivity', 'leak-test', '{}',
            '00000000-0000-0000-0000-0000000000d2', '{"value":1}', 0.5, 'raw',
            jsonb_build_array(jsonb_build_object('kind','claim_version','id',a,'role','derived_from')));
    exception when others then
        failed := true;
        raise notice 'erwartet abgelehnt: %', sqlerrm;
    end;
    assert failed, 'Scope-Regel hat nicht gegriffen';
end $$;

\echo '== Projekt B darf NICHT von Projekt A abhängen (Fehler erwartet)'
do $$
declare a uuid; failed boolean := false;
begin
    select cv.id into a from claim_versions cv join claims c on c.id = cv.claim_id where c.subject = 'bauteil:K1';
    begin
        perform record_claim_version('00000000-0000-0000-0000-000000000004',
            'material.property.thermal_conductivity', 'leak-test', '{}',
            '00000000-0000-0000-0000-0000000000d2', '{"value":1}', 0.5, 'raw',
            jsonb_build_array(jsonb_build_object('kind','claim_version','id',a,'role','derived_from')));
    exception when others then
        failed := true;
    end;
    assert failed, 'Seitliche Kante wurde nicht verhindert';
end $$;

\echo '== Schreibpfad: drei Vorschläge eines Modells'
insert into proposals (id, scope_id, proposed_by, term_id, subject, conditions, value, evidence) values
    -- ohne Evidenz → abgelehnt
    ('00000000-0000-0000-0000-00000000c001', '00000000-0000-0000-0000-000000000001',
     '00000000-0000-0000-0000-0000000000a2', 'material.property.thermal_conductivity',
     'material:Y', '{"temperature_K":300}', '{"value":120}', '[]'),
    -- eine Herkunftslinie → Prüfwarteschlange
    ('00000000-0000-0000-0000-00000000c002', '00000000-0000-0000-0000-000000000001',
     '00000000-0000-0000-0000-0000000000a2', 'material.property.thermal_conductivity',
     'material:X', '{"temperature_K":300,"note":"lab B only"}', '{"value":398.5}',
     '[{"kind":"observation","id":"00000000-0000-0000-0000-00000000b002","role":"supports"}]'),
    -- zwei unabhängige Linien → übernommen
    ('00000000-0000-0000-0000-00000000c003', '00000000-0000-0000-0000-000000000001',
     '00000000-0000-0000-0000-0000000000a2', 'material.property.thermal_conductivity',
     'material:X', '{"temperature_K":300,"note":"B and C"}', '{"value":375,"spread":"high"}',
     '[{"kind":"observation","id":"00000000-0000-0000-0000-00000000b002","role":"supports"},
       {"kind":"observation","id":"00000000-0000-0000-0000-00000000b003","role":"supports"}]');

do $$ begin
    assert evaluate_proposal('00000000-0000-0000-0000-00000000c001', '00000000-0000-0000-0000-0000000000d3') = 'rejected';
    assert evaluate_proposal('00000000-0000-0000-0000-00000000c002', '00000000-0000-0000-0000-0000000000d3') = 'needs_review';
    assert evaluate_proposal('00000000-0000-0000-0000-00000000c003', '00000000-0000-0000-0000-0000000000d3') = 'accepted';
end $$;

select id, status, check_results from proposals order by id;

\echo '== Episoden in Projekt A → prozedurales Wissen'
insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
    ('00000000-0000-0000-0000-00000000e001', '00000000-0000-0000-0000-000000000003', 'episode', 'agent.episode',
     '{"task":"Migration Schema","approach":"expand-contract","outcome":"success"}', 'run:1', '00000000-0000-0000-0000-0000000000a2'),
    ('00000000-0000-0000-0000-00000000e002', '00000000-0000-0000-0000-000000000003', 'episode', 'agent.episode',
     '{"task":"Migration Schema","approach":"expand-contract","outcome":"success"}', 'run:2', '00000000-0000-0000-0000-0000000000a2'),
    ('00000000-0000-0000-0000-00000000e003', '00000000-0000-0000-0000-000000000003', 'episode', 'agent.episode',
     '{"task":"Migration Schema","approach":"big-bang","outcome":"failure"}', 'run:3', '00000000-0000-0000-0000-0000000000a2');

do $$ declare v uuid; begin
    v := record_claim_version('00000000-0000-0000-0000-000000000003',
        'agent.procedure', 'task:schema-migration', '{}',
        '00000000-0000-0000-0000-0000000000d4',
        '{"recommend":"expand-contract","success":"2/2","alternative_failed":"big-bang 0/1"}', 0.7, 'raw',
        '[{"kind":"observation","id":"00000000-0000-0000-0000-00000000e001","role":"supports"},
          {"kind":"observation","id":"00000000-0000-0000-0000-00000000e002","role":"supports"},
          {"kind":"observation","id":"00000000-0000-0000-0000-00000000e003","role":"supports"}]');
end $$;

\echo '== Mensch widerspricht dem gelernten Vorgehen: Aussage wird neu abgeleitet'
insert into observations (scope_id, kind, payload, lineage_key, recorded_by, target_claim_id)
select '00000000-0000-0000-0000-000000000003', 'human_judgement',
       '{"verdict":"run:2 war kein echter Erfolg"}', 'reviewer', '00000000-0000-0000-0000-0000000000a3', c.id
  from claims c where c.subject = 'task:schema-migration';

do $$ begin
    assert (select cv.status from claim_versions cv join claims c on c.id = cv.claim_id
             where c.subject = 'task:schema-migration' and cv.status <> 'superseded') = 'stale';
end $$;

\echo '== Lesezugriff mit RLS: Projekt B sieht Projekt A nicht'
set role lm_reader;
set app.scope = '00000000-0000-0000-0000-000000000004';
do $$ begin
    assert (select count(*) from claims where subject in ('bauteil:K1','task:schema-migration')) = 0,
        'Projekt B sieht Daten von Projekt A';
    assert (select count(*) from claims where subject = 'material:X') > 0,
        'Projekt B sieht öffentliches Wissen nicht';
end $$;
set app.scope = '00000000-0000-0000-0000-000000000003';
do $$ begin
    assert (select count(*) from claims where subject = 'bauteil:K1') = 1;
end $$;
reset role;

\echo '== Gärtner: ungeerdete Aussagen und Stichprobe'
select count(*) as ungrounded from ungrounded_claim_versions();
select sample_for_audit(2) as audit_jobs;

\echo '== Alle Prüfungen bestanden'
