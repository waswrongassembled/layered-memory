-- Läuft als letztes Beispiel: lm_reader darf genau die freigegebenen
-- Funktionen im Schema public ausführen, keine weiteren (Review A1).
-- Neue lesende Funktion? Hier und in einer neuen Schemadatei freigeben.

\echo '== Allowlist der Funktionen für lm_reader'
do $$
declare
    allowed text[] := array[
        'claim_evidence_for', 'claims_as_of', 'observation_is_current', 'provenance', 'scope_ancestors', 'term_ancestors',
        'wave_status',
        'ungrounded_claim_versions', 'visible_scopes'];
    extra text;
begin
    select string_agg(p.oid::regprocedure::text, ', ') into extra
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and has_function_privilege('lm_reader', p.oid, 'execute')
       and p.proname <> all (allowed);
    assert extra is null, format('lm_reader darf zusätzlich ausführen: %s', extra);
end $$;

\echo '== Neue Funktion ist standardmäßig nicht ausführbar'
create function _probe_default_privilege() returns int language sql as 'select 1';
do $$ begin
    assert not has_function_privilege('lm_reader', '_probe_default_privilege()', 'execute'),
        'Standardrecht von PUBLIC auf neue Funktionen ist nicht entzogen';
end $$;
drop function _probe_default_privilege();

\echo '== Allowlist bestanden'
