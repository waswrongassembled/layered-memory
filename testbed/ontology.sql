-- Testbed Domäne 1 (Wikidata): Stammdaten und Ontologie.
-- Wird nach schema/*.sql in die Testbed-Datenbank eingespielt
-- (make testbed-db). Abgeleitete Begriffe aus Phase 3 kommen hier dazu.

insert into scopes (id, kind, name)
values ('00000000-0000-0000-0000-000000000001', 'public', 'public')
on conflict (id) do nothing;

insert into actors (id, kind, display_name)
values ('00000000-0000-0000-0001-000000000001', 'service', 'testbed-wikidata-import')
on conflict (id) do nothing;

insert into terms (id, parent_id, label, unit) values
    ('place',                        null,    'Ort',                        null),
    ('place.population',             'place', 'Einwohnerzahl',              null),
    ('place.area',                   'place', 'Fläche',                     'km2'),
    ('place.country',                'place', 'Staat',                      null),
    ('place.head_of_government',     'place', 'Regierungschef/Bürgermeister', null),
    ('place.elevation',              'place', 'Höhe über dem Meer',         'm')
on conflict (id) do nothing;

-- Abgeleitete Begriffe (Phase 3)
insert into terms (id, parent_id, label, unit) values
    ('place.population_series',  'place', 'Einwohner-Zeitreihe',                null),
    ('place.population_density', 'place', 'Bevölkerungsdichte',                 'per_km2'),
    ('place.population_growth',  'place', 'Jährliche Wachstumsrate (CAGR)',     null),
    ('place.population_ranking', 'place', 'Rangliste der Hauptstädte je Jahr', null)
on conflict (id) do nothing;

-- Ableiter-Eingaben suchen Beobachtungen je Begriff und Entität
create index if not exists observations_term_entity
    on observations (term_id, (payload->>'entity'));

-- Sitzungen von Agenten (M4): Projekt-Scope unter public, Akteur des Testagenten
insert into scopes (id, parent_id, kind, name) values
    ('00000000-0000-0000-0000-0000000000c2', '00000000-0000-0000-0000-000000000001', 'org', 'org:testbed'),
    ('00000000-0000-0000-0000-0000000000c3', '00000000-0000-0000-0000-0000000000c2', 'project', 'project:testbed-agent')
on conflict (id) do nothing;
insert into actors (id, kind, display_name)
values ('00000000-0000-0000-0001-000000000002', 'model', 'testbed-agent')
on conflict (id) do nothing;

-- Wertvertrag (ADR-0015, schema/011): Stichtag → Jahr, außer bei
-- abweichender Genauigkeit. Entspricht derivers.claim_conditions; SQL
-- macht die Regel verbindlich, Python nutzt sie zum Suchen der Ziele.
-- Werte bleiben exakt: eine Toleranz beim Early Cutoff würde Abhängige
-- aus leicht abweichenden Eingaben fortschreiben und den Verlustfrei-
-- Vergleich gegen die Neuberechnung brechen (open-questions #23).
insert into term_contracts (term_id, condition_rules) values
    ('place.population', '{"point_in_time": {"op": "year", "unless": "precision"}}')
on conflict (term_id) do nothing;

-- Worker als Akteur für automatische Releases bei Leerlauf (ADR-0019, schema/012)
insert into actors (id, kind, display_name)
values ('00000000-0000-0000-0001-000000000003', 'service', 'testbed-worker')
on conflict (id) do nothing;

-- Two tolerances (ADR-0022, schema/018): values within 1 % support each
-- other; early cutoff stays exact so the loss-free check stays exact.
update term_contracts set value_path = '{amount}', agreement_tolerance = 0.01
 where term_id = 'place.population';
insert into term_contracts (term_id, value_path, agreement_tolerance) values
    ('place.area', '{amount}', 0.01), ('place.elevation', '{amount}', 0.01)
on conflict (term_id) do nothing;
