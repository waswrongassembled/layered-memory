-- layered-memory: Korrekturen zu 015 nach Sicherheitsbefund (01.12.2026)
--   1. Kein Inhaltshash: SHA-256 über kleine Werte ({"likes":"tea"}) ist
--      durch Durchprobieren umkehrbar. Nachvollziehbarkeit stattdessen über
--      die ID des Löschantrags. Subjekte werden durch Zufalls-IDs ersetzt.
--   2. Schattenpfad: Schatten-Ableiter schreiben Läufe und shadow_diff ohne
--      claim_versions. Erfasst werden jetzt auch Prüfeinträge zu betroffenen
--      (Begriff, Subjekt) und zu betroffenen Läufen, und deren Läufe.

alter table claim_versions  drop column erased_hash,
    add column erasure_request_id uuid references erasure_requests(id);
alter table derivation_runs drop column erased_hash,
    add column erasure_request_id uuid references erasure_requests(id);

create or replace function purge_erasure(p_request uuid) returns integer
language plpgsql as $$
declare
    r          erasure_requests;
    v_current  integer;
    n          integer;
begin
    select * into r from erasure_requests where id = p_request for update;
    if r.id is null then
        raise exception 'unbekannter Löschantrag %', p_request;
    end if;
    create temp table _erase on commit drop as
        select claim_version_id as id from erasure_affected_versions(r.data_key_id);

    select count(*) into v_current from claim_versions cv join _erase e on e.id = cv.id
     where cv.status in ('active','stale','contested');
    if v_current > 0 then
        raise exception 'Löschantrag %: % aktuelle Versionen hängen noch an gelöschten Beobachtungen; erst neu berechnen',
            p_request, v_current;
    end if;

    -- betroffene Aussagen und Läufe vor dem Umschreiben der Subjekte festhalten
    create temp table _claims on commit drop as
        select distinct c.id, c.scope_id, c.term_id, c.subject
          from claims c join claim_versions cv on cv.claim_id = c.id join _erase e on e.id = cv.id;
    create temp table _items on commit drop as
        select ri.id, nullif(ri.details->>'derivation_run', '')::uuid as run_id
          from review_items ri
         where ri.claim_id in (select id from _claims)
            or ri.details->>'claim_version'  in (select id::text from _erase)
            or ri.details->>'active_version' in (select id::text from _erase)
            or exists (select 1 from _claims c
                        where c.scope_id = ri.scope_id and c.term_id = ri.details->>'term'
                          and c.subject = ri.details->>'subject');
    create temp table _runs on commit drop as
        select derivation_run_id as id from claim_versions cv join _erase e on e.id = cv.id
      union
        select run_id from _items where run_id is not null;

    update claim_versions cv
       set value = '{"erased": true}'::jsonb,
           erased_at = coalesce(cv.erased_at, now()),
           erasure_request_id = coalesce(cv.erasure_request_id, p_request)
      from _erase e where e.id = cv.id;
    get diagnostics n = row_count;

    update derivation_runs dr
       set output = '{"erased": true}'::jsonb,
           erased_at = coalesce(dr.erased_at, now()),
           erasure_request_id = coalesce(dr.erasure_request_id, p_request)
     where dr.id in (select id from _runs);

    update review_items set details = jsonb_build_object('erased', true, 'erasure_request', p_request)
     where id in (select id from _items);

    -- Aussage-Identität kann personenbezogen sein (Subjekt = Person), wenn
    -- keine Version ohne Löschbezug übrig ist
    update claims c
       set subject = 'erased:' || gen_random_uuid()::text,
           conditions = '{}'::jsonb
     where c.id in (select id from _claims)
       and not exists (select 1 from claim_versions cv where cv.claim_id = c.id and cv.erased_at is null)
       and c.subject not like 'erased:%';

    delete from latent_index li using _erase e where li.claim_version_id = e.id;
    delete from latent_index li using observations o
     where li.observation_id = o.id and o.data_key_id = r.data_key_id;

    update erasure_requests set purged_at = now(), purged_versions = n where id = p_request;
    return n;
end $$;
