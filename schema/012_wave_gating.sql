-- layered-memory: Lesen während einer Welle (ADR-0019, MemTX-Gating,
-- Schwachstelle 8 Teil „aus letztem konsistenten Release lesen“)
--
-- Während einer Welle sind Aussagen teils neu, teils 'stale', teils noch
-- nicht berechnet: Dichte neu, Einwohnerzahl alt, oder eine Aussage fehlt
-- ganz, weil ihre Version 'stale' ist. Wer dann liest, bekommt einen Stand,
-- den es nie gab. Gegenmaßnahme: Der Worker legt bei Leerlauf ein Release
-- an (falls sich seit dem letzten etwas geändert hat); Leser fragen
-- wave_status und lesen während einer Welle aus dem letzten Release.

-- Offene Arbeit, die Aussagen im Scope oder seinen Vorfahren ändern kann.
-- security definer: lm_reader sieht jobs/outbox_events nicht, nur die Zahlen.
create function wave_status(p_scope uuid) returns jsonb
language sql stable security definer set search_path = public, pg_temp as $$
    with s as (select scope_ancestors(p_scope) as id),
    n as (
        select (select count(*) from outbox_events where processed_at is null
                   and scope_id in (select id from s))                     as unrouted,
               (select count(*) from jobs where status in ('queued','running')
                   and scope_id in (select id from s))                     as open_jobs,
               (select count(*) from jobs where status = 'failed'
                   and scope_id in (select id from s))                     as failed_jobs,
               (select count(*) from claim_versions where status = 'stale'
                   and scope_id in (select id from s))                     as stale
    )
    select jsonb_build_object('unrouted', unrouted, 'open_jobs', open_jobs,
                              'failed_jobs', failed_jobs, 'stale', stale,
                              'wave_open', unrouted + open_jobs > 0)
      from n
$$;

revoke execute on function wave_status(uuid) from public;
grant execute on function wave_status(uuid) to lm_reader;

-- Bei Leerlauf: Release anlegen, wenn seit dem letzten eine Version
-- geschrieben, ersetzt oder als 'stale' markiert wurde. Nur Eigentümer
-- (Worker). Gibt die Release-ID zurück, sonst null.
create function release_if_settled(p_scope uuid, p_actor uuid) returns uuid
language plpgsql as $$
declare
    v_last timestamptz;
    v_ws   jsonb := wave_status(p_scope);
begin
    if (v_ws->>'wave_open')::boolean then
        return null;
    end if;
    select max(created_at) into v_last from releases where scope_id = p_scope and label like 'auto:%';
    if v_last is not null and not exists (
        select 1 from claim_versions
         where scope_id in (select scope_ancestors(p_scope))
           and (recorded_at > v_last or superseded_at > v_last))
    then
        return null;
    end if;
    return create_release(p_scope, 'auto:' || to_char(clock_timestamp(), 'YYYY-MM-DD"T"HH24:MI:SS.MS'),
                          p_actor);
end $$;
