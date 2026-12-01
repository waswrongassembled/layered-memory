-- Beispiel 6: Wertvertrag je Begriff (ADR-0015, Schwachstelle 5).
-- Testfall aus testbed-plan: 300 K und 300,0 K ergeben eine Aussage,
-- 300 K und 310 K zwei. Dazu: Stichtag → Jahr, relative Toleranz ohne
-- Drift, Mengengleichheit.

\echo '== Stammdaten für Beispiel 6'
insert into terms (id, parent_id, label) values
    ('t6.conductivity', null, 'Leitfähigkeit bei Temperatur'),
    ('t6.population',   null, 'Einwohner'),
    ('t6.members',      null, 'Mitglieder');
insert into derivers (id, name, version, kind) values
    ('00000000-0000-0000-0006-0000000000d1', 't6_value', '1', 'computation');
insert into term_contracts (term_id, condition_rules) values
    ('t6.conductivity', '{"temperature": {"op": "quantity", "unit": "K", "digits": 2},
                          "point_in_time": {"op": "year", "unless": "precision"}}');
insert into term_contracts (term_id, value_equality, value_path, cutoff_tolerance) values
    ('t6.population', 'relative', '{amount}', 0.01);
insert into term_contracts (term_id, value_equality, value_path) values
    ('t6.members', 'set', '{items}');

insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by)
values ('00000000-0000-0000-0006-00000000b001', '00000000-0000-0000-0000-000000000001',
        'measurement', 't6.conductivity', '{"v": 1}', 'l:6', '00000000-0000-0000-0000-0000000000a1');

create function pg_temp.rec(p_term text, p_cond jsonb, p_val jsonb) returns uuid language sql as $$
    select record_claim_version('00000000-0000-0000-0000-000000000001', p_term, 'E6', p_cond,
        '00000000-0000-0000-0006-0000000000d1', p_val, 1, 'deterministic',
        '[{"kind":"observation","id":"00000000-0000-0000-0006-00000000b001"}]'::jsonb)
$$;

\echo '== 300 K, 300.0 K, 26.85 °C → eine Aussage; 310 K → zweite'
select pg_temp.rec('t6.conductivity', '{"temperature": {"amount": 300, "unit": "K"}}', '{"s": 5.9}');
select pg_temp.rec('t6.conductivity', '{"temperature": {"amount": 300.0, "unit": "K"}}', '{"s": 5.9}');
select pg_temp.rec('t6.conductivity', '{"temperature": {"amount": "26.85", "unit": "Cel"}}', '{"s": 5.9}');
select pg_temp.rec('t6.conductivity', '{"temperature": {"amount": 310, "unit": "K"}}', '{"s": 5.7}');
do $$ begin
    assert (select count(*) from claims where term_id = 't6.conductivity') = 2,
        'Temperaturbedingungen nicht kanonisiert';
    assert (select count(*) from claim_versions cv join claims c on c.id = cv.claim_id
             where c.term_id = 't6.conductivity'
               and c.conditions = '{"temperature": {"amount": 300, "unit": "K"}}') = 3,
        '300 K hat nicht drei Versionen';
    assert (select count(*) from claim_versions cv join claims c on c.id = cv.claim_id
             where c.term_id = 't6.conductivity' and cv.equivalent_to is not null) = 2,
        'gleicher Wert unter kanonischer Bedingung nicht gleichwertig';
end $$;

\echo '== Stichtag → Jahr, außer bei abweichender Genauigkeit; idempotent'
do $$ begin
    assert canonical_conditions('t6.conductivity', '{"point_in_time": "2016-01-01"}')
           = '{"point_in_time": "2016"}';
    assert canonical_conditions('t6.conductivity', '{"point_in_time": "2016-01-01", "precision": 8}')
           = '{"point_in_time": "2016-01-01", "precision": 8}';
    assert canonical_conditions('t6.conductivity',
               canonical_conditions('t6.conductivity', '{"temperature": {"amount": "26.85", "unit": "Cel"}}'))
           = '{"temperature": {"amount": 300, "unit": "K"}}';
    assert canonical_conditions('ohne_vertrag', '{"x": "2016-01-01"}') = '{"x": "2016-01-01"}';
    begin
        perform canonical_conditions('t6.conductivity', '{"temperature": {"amount": 1, "unit": "m"}}');
        assert false, 'falsche Einheit akzeptiert';
    exception when raise_exception then null;
    end;
end $$;

\echo '== Relative Toleranz 1 %: Vergleich gegen den Anker, keine Drift'
select pg_temp.rec('t6.population', '{}', '{"amount": 1000, "unit": "1"}') as p1 \gset
select pg_temp.rec('t6.population', '{}', '{"amount": 1005, "unit": "1"}') as p2 \gset
select pg_temp.rec('t6.population', '{}', '{"amount": 1009, "unit": "1"}') as p3 \gset
select pg_temp.rec('t6.population', '{}', '{"amount": 1012, "unit": "1"}') as p4 \gset
select pg_temp.rec('t6.population', '{}', '{"amount": 1012, "unit": "x"}') as p5 \gset
select (select equivalent_to from claim_versions where id = :'p2') = :'p1'::uuid as e2,
       (select equivalent_to from claim_versions where id = :'p3') = :'p2'::uuid as e3,
       (select equivalent_to from claim_versions where id = :'p4') is null as e4,
       (select equivalent_to from claim_versions where id = :'p5') is null as e5 \gset
\if :e2
\else
  \echo 'FEHLER: 0,5 % nicht gleichwertig'
  select 1/0;
\endif
\if :e3
\else
  \echo 'FEHLER: 0,9 % gegen Anker nicht gleichwertig'
  select 1/0;
\endif
\if :e4
\else
  \echo 'FEHLER: Drift: 1,2 % gegen Anker als gleichwertig gewertet'
  select 1/0;
\endif
\if :e5
\else
  \echo 'FEHLER: andere Einheit als gleichwertig gewertet'
  select 1/0;
\endif

\echo '== Mengengleichheit: Reihenfolge egal, Inhalt nicht'
do $$ begin
    assert values_equivalent('t6.members', '{"items": ["a","b"]}', '{"items": ["b","a"]}');
    assert not values_equivalent('t6.members', '{"items": ["a","b"]}', '{"items": ["a","c"]}');
    assert not values_equivalent('t6.members', '{"items": ["a"], "n": 1}', '{"items": ["a"], "n": 2}');
    assert values_equivalent('ohne_vertrag', '{"a": 300}', '{"a": 300.0}');
    assert not values_equivalent('ohne_vertrag', '{"a": 300}', '{"a": 301}');
end $$;

\echo '== Beispiel 6 bestanden'
