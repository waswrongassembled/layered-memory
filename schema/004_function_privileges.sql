-- layered-memory: Ausführungsrechte auf Funktionen einschränken
-- Review 01.12.2026, Befund A1: lm_reader (und über PUBLIC jede Rolle) durfte
-- alle Funktionen ausführen, auch die security-definer-Funktion
-- invalidate_dependents. Damit konnte ein Leser Aussagen fremder Scopes auf
-- 'stale' setzen und Jobs anlegen.
--
-- Regel ab hier: Funktionen sind standardmäßig nicht ausführbar. Leserollen
-- bekommen nur Funktionen, die nichts schreiben und als Aufrufer laufen
-- (RLS greift). Schreibende Funktionen ruft nur der Eigentümer bzw. eine
-- künftige Worker-Rolle auf.

revoke execute on all functions in schema public from public;
revoke execute on all functions in schema public from lm_reader;
alter default privileges in schema public revoke execute on functions from public;

grant execute on function
    visible_scopes(),
    scope_ancestors(uuid),
    term_ancestors(text),
    claims_as_of(uuid, timestamptz),
    provenance(uuid),
    ungrounded_claim_versions()
to lm_reader;

-- security definer nur mit festem search_path, sonst kann ein Aufrufer
-- Objekte gleichen Namens unterschieben
alter function invalidate_dependents(uuid, uuid) set search_path = public, pg_temp;
