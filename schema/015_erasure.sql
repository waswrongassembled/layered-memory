-- layered-memory: Löschung je Person mit Kaskade und physischem Entfernen
-- abgeleiteter Inhalte (ADR-0017, schließt Review A3)
--
-- Zwei Schritte:
--   request_erasure(Schlüssel)  Schlüssel als vernichtet markieren (der
--       Schlüssel selbst liegt im Keystore und wird dort gelöscht), jede
--       aktuelle Beobachtung mit diesem Schlüssel durch eine Rückzugs-
--       Beobachtung überholen. Die normale Invalidierung läuft an.
--   purge_erasure(Antrag)  nach der Neuberechnung: alle Aussageversionen,
--       die transitiv von den gelöschten Beobachtungen abhängen, verlieren
--       ihren Inhalt (Wert, Ableitungsergebnis, Subjekt/Bedingungen der
--       Aussage, Prüfeinträge, Cache-Vektoren). Zeilen, Kanten und ein
--       SHA-256 des alten Inhalts bleiben für die Nachvollziehbarkeit.
--       Hängt noch eine aktuelle Version daran (Welle nicht fertig), wird
--       abgelehnt.
-- L0 bleibt append-only: Der personenbezogene Inhalt der Beobachtung ist
-- verschlüsselt und mit dem Schlüssel unlesbar (Crypto-Shredding, ADR-0009).

-- Schlüssel je betroffener Person (ADR-0017 Punkt 1): pseudonyme Referenz,
-- nie Name oder E-Mail
alter table data_keys add column subject_ref text;

alter table claim_versions
    add column erased_at   timestamptz,
    add column erased_hash text;
alter table derivation_runs
    add column erased_at   timestamptz,
    add column erased_hash text;

create table erasure_requests (
    id               uuid primary key default gen_random_uuid(),
    data_key_id      uuid not null references data_keys(id),
    requested_by     uuid not null references actors(id),
    requested_at     timestamptz not null default now(),
    retractions      integer not null,
    purged_at        timestamptz,
    purged_versions  integer
);

create function request_erasure(p_key uuid, p_actor uuid) returns uuid
language plpgsql as $$
declare
    k     data_keys;
    v_req uuid;
    n     integer;
begin
    select * into k from data_keys where id = p_key for update;
    if k.id is null then
        raise exception 'unbekannter Datenschlüssel %', p_key;
    end if;
    update data_keys set shredded_at = coalesce(shredded_at, now()) where id = p_key;

    -- Rückzug trägt denselben Schlüssel: zurückgezogene Versionen kopieren
    -- den alten Wert und hängen an dieser Beobachtung, nicht an der gelöschten
    insert into observations (scope_id, kind, term_id, lineage_key, recorded_by,
                              supersedes_observation_id, observed_at, data_key_id)
    select o.scope_id, 'retraction', o.term_id, 'erasure', p_actor, o.id, now(), p_key
      from observations o
     where o.data_key_id = p_key and o.kind <> 'retraction'
       and observation_is_current(o.id);
    get diagnostics n = row_count;

    insert into erasure_requests (data_key_id, requested_by, retractions)
    values (p_key, p_actor, n) returning id into v_req;
    return v_req;
end $$;

-- Alle Versionen, die transitiv von Beobachtungen mit diesem Schlüssel abhängen
create function erasure_affected_versions(p_key uuid) returns table (claim_version_id uuid)
language sql stable as $$
    with recursive down(id) as (
        select ci.claim_version_id
          from claim_inputs ci join observations o on o.id = ci.input_observation_id
         where o.data_key_id = p_key
      union
        select ci.claim_version_id from claim_inputs ci join down on ci.input_claim_version_id = down.id
    )
    select id from down
$$;

create function purge_erasure(p_request uuid) returns integer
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

    update claim_versions cv
       set erased_hash = coalesce(cv.erased_hash, encode(digest(cv.value::text, 'sha256'), 'hex')),
           value = '{"erased": true}'::jsonb,
           erased_at = coalesce(cv.erased_at, now())
      from _erase e where e.id = cv.id;
    get diagnostics n = row_count;

    update derivation_runs dr
       set erased_hash = coalesce(dr.erased_hash, encode(digest(coalesce(dr.output::text, ''), 'sha256'), 'hex')),
           output = '{"erased": true}'::jsonb,
           erased_at = coalesce(dr.erased_at, now())
     where dr.id in (select derivation_run_id from claim_versions cv join _erase e on e.id = cv.id);

    -- Aussage-Identität kann selbst personenbezogen sein (Subjekt = Person),
    -- wenn keine Version mehr ohne Löschbezug übrig ist
    update claims c
       set subject = 'erased:' || encode(digest(c.subject || c.conditions::text, 'sha256'), 'hex'),
           conditions = '{}'::jsonb
     where c.id in (select cv.claim_id from claim_versions cv join _erase e on e.id = cv.id)
       and not exists (select 1 from claim_versions cv where cv.claim_id = c.id and cv.erased_at is null)
       and c.subject not like 'erased:%';

    update review_items ri set details = jsonb_build_object('erased', true)
     where ri.claim_id in (select cv.claim_id from claim_versions cv join _erase e on e.id = cv.id)
        or ri.details->>'claim_version' in (select id::text from _erase)
        or ri.details->>'active_version' in (select id::text from _erase);

    delete from latent_index li using _erase e where li.claim_version_id = e.id;
    delete from latent_index li using observations o
     where li.observation_id = o.id and o.data_key_id = r.data_key_id;

    update erasure_requests set purged_at = now(), purged_versions = n where id = p_request;
    return n;
end $$;
