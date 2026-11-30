-- Beispiel 1: Messungen → kalibrierte Werte (L1) → Materialeigenschaft (L2)
-- Werte und Labore sind fiktiv. Läuft mit ON_ERROR_STOP; Prüfungen per assert.

\echo '== Stammdaten'
insert into scopes (id, kind, name) values ('00000000-0000-0000-0000-000000000001', 'public', 'public');
insert into actors (id, kind, display_name) values
    ('00000000-0000-0000-0000-0000000000a1', 'service', 'ingest'),
    ('00000000-0000-0000-0000-0000000000a2', 'model',   'agent-1'),
    ('00000000-0000-0000-0000-0000000000a3', 'person',  'reviewer');

insert into terms (id, parent_id, label, unit) values
    ('material',                                  null,                         'Material', null),
    ('material.property',                         'material',                   'Materialeigenschaft', null),
    ('material.property.thermal_conductivity',    'material.property',          'Wärmeleitfähigkeit', 'W/(m*K)'),
    ('material.measurement',                      'material',                   'Messung', null),
    ('material.measurement.thermal_conductivity', 'material.measurement',       'Messung Wärmeleitfähigkeit', 'W/(m*K)');

insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0000-0000000000d1', 'calibrate', '1', 'computation'),
    ('00000000-0000-0000-0000-0000000000d2', 'aggregate_property', '1', 'computation');

-- Kalibrierer abonniert alle Messungen unter 'material.measurement' (inkl. Unterbegriffe)
insert into subscriptions values
    ('00000000-0000-0000-0000-0000000000d1', 'observation', 'material.measurement', true),
    ('00000000-0000-0000-0000-0000000000d2', 'claim', 'material.measurement.thermal_conductivity', false);

\echo '== L0: zwei Messungen aus unabhängigen Laboren'
insert into observations (id, scope_id, kind, term_id, payload, conditions, uncertainty, lineage_key, recorded_by) values
    ('00000000-0000-0000-0000-00000000b001', '00000000-0000-0000-0000-000000000001', 'measurement',
     'material.measurement.thermal_conductivity', '{"material":"X","raw":401.0}', '{"temperature_K":300}',
     '{"sigma":2.0}', 'lab:A/instrument:7', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0000-00000000b002', '00000000-0000-0000-0000-000000000001', 'measurement',
     'material.measurement.thermal_conductivity', '{"material":"X","raw":398.5}', '{"temperature_K":300}',
     '{"sigma":1.5}', 'lab:B/instrument:2', '00000000-0000-0000-0000-0000000000a1');

\echo '== Router: Ereignisse → Jobs über Ontologie-Abonnements'
do $$ declare n int; begin
    n := route_outbox();
    assert n = 2, format('erwartet 2 Jobs für den Kalibrierer, bekommen %s', n);
end $$;

\echo '== Worker simuliert: L1 kalibrierte Werte, L2 Eigenschaft'
do $$
declare l1a uuid; l1b uuid; l2 uuid;
begin
    l1a := record_claim_version('00000000-0000-0000-0000-000000000001',
        'material.measurement.thermal_conductivity', 'material:X/lab:A', '{"temperature_K":300}',
        '00000000-0000-0000-0000-0000000000d1', '{"value":400.2}', 0.95, 'calibrated',
        '[{"kind":"observation","id":"00000000-0000-0000-0000-00000000b001","role":"derived_from"}]');
    l1b := record_claim_version('00000000-0000-0000-0000-000000000001',
        'material.measurement.thermal_conductivity', 'material:X/lab:B', '{"temperature_K":300}',
        '00000000-0000-0000-0000-0000000000d1', '{"value":399.0}', 0.95, 'calibrated',
        '[{"kind":"observation","id":"00000000-0000-0000-0000-00000000b002","role":"derived_from"}]');
    l2 := record_claim_version('00000000-0000-0000-0000-000000000001',
        'material.property.thermal_conductivity', 'material:X', '{"temperature_K":300}',
        '00000000-0000-0000-0000-0000000000d2', '{"value":399.6,"n":2}', 0.9, 'calibrated',
        jsonb_build_array(
            jsonb_build_object('kind','claim_version','id',l1a,'role','supports'),
            jsonb_build_object('kind','claim_version','id',l1b,'role','supports')));
    update jobs set status = 'done' where status = 'queued';
end $$;

\echo '== Herkunft der L2-Aussage bis zu den Beobachtungen'
select p.depth, p.deriver, p.role, p.observation_kind, p.lineage_key
  from claims c
  join claim_versions cv on cv.claim_id = c.id and cv.status = 'active'
  cross join lateral provenance(cv.id) p
 where c.subject = 'material:X' and c.term_id = 'material.property.thermal_conductivity';

\echo '== Labor A meldet Kalibrierfehler: Rückzug unten löst Welle nach oben aus'
insert into observations (scope_id, kind, payload, lineage_key, recorded_by, supersedes_observation_id)
values ('00000000-0000-0000-0000-000000000001', 'retraction', '{"reason":"Kalibrierfehler Instrument 7"}',
        'lab:A/instrument:7', '00000000-0000-0000-0000-0000000000a1',
        '00000000-0000-0000-0000-00000000b001');

do $$ declare n_stale int; n_jobs int; max_depth int; begin
    select count(*) into n_stale from claim_versions where status = 'stale';
    select count(*), max(depth) into n_jobs, max_depth from jobs where status = 'queued' and reason = 'invalidated';
    assert n_stale = 2, format('erwartet 2 stale (L1 Lab A + L2), bekommen %s', n_stale);
    assert n_jobs = 2 and max_depth = 2, format('erwartet 2 Jobs bis Tiefe 2, bekommen %s / %s', n_jobs, max_depth);
end $$;

select c.subject, c.term_id, cv.version, cv.status, j.depth as job_depth
  from claim_versions cv join claims c on c.id = cv.claim_id
  left join jobs j on j.target_claim_id = c.id and j.status = 'queued'
 where cv.status in ('active','stale') order by j.depth nulls first;

\echo '== Worker: Tiefe 1 zuerst (L1 Lab A zurückgezogen), dann Tiefe 2 (L2 nur noch Lab B)'
do $$
declare l1a uuid; l1b uuid; l2 uuid;
begin
    select cv.id into l1a from claim_versions cv join claims c on c.id = cv.claim_id
     where c.subject = 'material:X/lab:A' and cv.status = 'stale';
    update claim_versions set status = 'retracted', superseded_at = now() where id = l1a;
    update jobs set status = 'done'
     where target_claim_id = (select claim_id from claim_versions where id = l1a);

    select cv.id into l1b from claim_versions cv join claims c on c.id = cv.claim_id
     where c.subject = 'material:X/lab:B' and cv.status = 'active';
    l2 := record_claim_version('00000000-0000-0000-0000-000000000001',
        'material.property.thermal_conductivity', 'material:X', '{"temperature_K":300}',
        '00000000-0000-0000-0000-0000000000d2', '{"value":399.0,"n":1}', 0.8, 'calibrated',
        jsonb_build_array(jsonb_build_object('kind','claim_version','id',l1b,'role','supports')));
end $$;

\echo '== Labor C misst deutlich anders: Aussage wird contested, nicht geglättet'
insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key, recorded_by) values
    ('00000000-0000-0000-0000-00000000b003', '00000000-0000-0000-0000-000000000001', 'measurement',
     'material.measurement.thermal_conductivity', '{"material":"X","raw":352.0}', '{"temperature_K":300}',
     'lab:C/instrument:1', '00000000-0000-0000-0000-0000000000a1');

do $$
declare l1b uuid; l2 uuid;
begin
    select cv.id into l1b from claim_versions cv join claims c on c.id = cv.claim_id
     where c.subject = 'material:X/lab:B' and cv.status = 'active';
    l2 := record_claim_version('00000000-0000-0000-0000-000000000001',
        'material.property.thermal_conductivity', 'material:X', '{"temperature_K":300}',
        '00000000-0000-0000-0000-0000000000d2', '{"value":399.0,"n":1}', 0.6, 'calibrated',
        jsonb_build_array(
            jsonb_build_object('kind','claim_version','id',l1b,'role','supports'),
            jsonb_build_object('kind','observation','id','00000000-0000-0000-0000-00000000b003','role','contradicts')));
    assert (select status from claim_versions where id = l2) = 'contested';
    assert exists (select 1 from review_items where kind = 'contested' and status = 'open');
end $$;

\echo '== Historie der Eigenschaft'
select cv.version, cv.value, cv.status, e.supporting_lineages, e.contradicting_lineages
  from claims c join claim_versions cv on cv.claim_id = c.id
  join claim_evidence e on e.claim_version_id = cv.id
 where c.subject = 'material:X' and c.term_id = 'material.property.thermal_conductivity'
 order by cv.version;

\echo '== Release einfrieren'
select create_release('00000000-0000-0000-0000-000000000001', 'Stand Beispiel 1',
                      '00000000-0000-0000-0000-0000000000a3') is not null as release_created;
