-- layered-memory: wave_status nur für den eigenen Scope (Sicherheitsbefund
-- zu 012, 01.12.2026). wave_status(uuid) war für lm_reader mit beliebiger
-- Scope-ID aufrufbar und verriet über die Jobzahlen, ob in fremden
-- Projekten gerade gerechnet wird. Leser bekommen jetzt wave_status()
-- ohne Parameter; der Scope kommt aus app.scope (gesetzt von der Sitzung,
-- nicht vom Modell). wave_status(uuid) bleibt für den Eigentümer (Worker,
-- release_if_settled).

revoke execute on function wave_status(uuid) from lm_reader;

create function wave_status() returns jsonb
language plpgsql stable security definer set search_path = public, pg_temp as $$
declare v_scope uuid := nullif(current_setting('app.scope', true), '')::uuid;
begin
    if v_scope is null then
        raise exception 'app.scope ist nicht gesetzt';
    end if;
    return wave_status(v_scope);
end $$;

revoke execute on function wave_status() from public;
grant execute on function wave_status() to lm_reader;
