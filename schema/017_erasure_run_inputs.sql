-- layered-memory: Löschung vollständig über Lauf-Eingaben (Sicherheitsbefund
-- zu 016, 01.12.2026)
--   1. derivation_run_inputs: Eingaben jedes Ableitungslaufs, auch im
--      Schattenzweig (dort gibt es keine claim_versions). purge_erasure
--      findet Läufe darüber statt über Subjekte oder Prüfeinträge.
--   2. Prüfeinträge nur, wenn sie eine gelöschte Version oder einen
--      gelöschten Lauf nennen, oder zu einer vollständig gelöschten Aussage
--      gehören (vorher zu breit: alle Einträge betroffener Aussagen).
--   3. Läufe nur leeren, wenn keine nicht gelöschte Version auf sie zeigt.
--   4. Nach dem Entfernen keine Rückverknüpfung zur Person: subject_ref des
--      Schlüssels wird geleert; Antrags-ID bleibt als Nachweis.
-- record_claim_version wie in 011, plus Eintrag der Lauf-Eingaben.

create table derivation_run_inputs (
    run_id            uuid not null references derivation_runs(id),
    observation_id    uuid references observations(id),
    claim_version_id  uuid references claim_versions(id),
    check (num_nonnulls(observation_id, claim_version_id) = 1)
);
create unique index derivation_run_inputs_uniq
    on derivation_run_inputs (run_id, coalesce(observation_id, claim_version_id));
create index derivation_run_inputs_obs on derivation_run_inputs (observation_id);
create index derivation_run_inputs_cv  on derivation_run_inputs (claim_version_id);

-- Bestand: Eingaben aus den Kanten der Versionen
insert into derivation_run_inputs (run_id, observation_id, claim_version_id)
select distinct cv.derivation_run_id, ci.input_observation_id, ci.input_claim_version_id
  from claim_versions cv join claim_inputs ci on ci.claim_version_id = cv.id
on conflict do nothing;

create or replace function record_claim_version(
    p_scope            uuid,
    p_term             text,
    p_subject          text,
    p_conditions       jsonb,
    p_deriver_id       uuid,
    p_value            jsonb,
    p_confidence       numeric,
    p_confidence_kind  text,
    p_inputs           jsonb
) returns uuid language plpgsql as $$
declare
    d           derivers;
    v_cond      jsonb;
    v_claim     uuid;
    v_run       uuid;
    v_old       uuid;
    v_anchor    jsonb;
    v_equiv     uuid;
    v_new       uuid;
    v_next      integer;
    v_status    text;
    x           jsonb;
begin
    if jsonb_array_length(coalesce(p_inputs, '[]'::jsonb)) = 0 then
        raise exception 'Aussage ohne Eingaben ist nicht erlaubt (ADR-0006/0007)';
    end if;
    select * into d from derivers where id = p_deriver_id;
    if d.id is null then
        raise exception 'unbekannter Ableiter %', p_deriver_id;
    elsif d.status = 'retired' then
        raise exception 'Ableiter %@% ist stillgelegt', d.name, d.version;
    end if;
    v_cond := canonical_conditions(p_term, p_conditions);

    v_status := case when exists (select 1 from jsonb_array_elements(p_inputs) e
                                  where e->>'role' = 'contradicts')
                     then 'contested' else 'active' end;

    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (p_scope, p_deriver_id, input_fingerprint(p_inputs), p_value)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = p_scope and deriver_id = p_deriver_id
       and input_fingerprint = input_fingerprint(p_inputs);

    -- 017: Eingaben jedes Laufs festhalten, auch im Schattenzweig
    insert into derivation_run_inputs (run_id, observation_id, claim_version_id)
    select v_run,
           case when ri->>'kind' = 'observation'   then (ri->>'id')::uuid end,
           case when ri->>'kind' = 'claim_version' then (ri->>'id')::uuid end
      from jsonb_array_elements(p_inputs) ri
    on conflict do nothing;

    if d.status = 'shadow' then
        perform record_shadow_result(p_scope, p_term, p_subject, v_cond, d, v_run,
                                     p_value, v_status);
        return null;
    end if;

    insert into claims (scope_id, term_id, subject, conditions)
    values (p_scope, p_term, p_subject, v_cond)
    on conflict (scope_id, term_id, subject, conditions) do nothing;
    select id into v_claim from claims
     where scope_id = p_scope and term_id = p_term and subject = p_subject
       and conditions = v_cond;

    select id into v_old from claim_versions
     where claim_id = v_claim and status in ('active','stale','contested')
     for update;
    select coalesce(max(version), 0) + 1 into v_next from claim_versions where claim_id = v_claim;

    if v_old is not null then
        -- ADR-0014/0015: gleichwertig nach Vertrag (gegen den Anker) und gleicher Status
        select value into v_anchor from claim_versions where id = equivalence_anchor(v_old);
        if d.early_cutoff and values_equivalent(p_term, v_anchor, p_value)
           and effective_status(v_old) = v_status then
            v_equiv := v_old;
        end if;
        update claim_versions set status = 'superseded', superseded_at = now() where id = v_old;
    end if;

    insert into claim_versions (scope_id, claim_id, version, value, confidence, confidence_kind,
                                status, derivation_run_id, equivalent_to)
    values (p_scope, v_claim, v_next, p_value, p_confidence, p_confidence_kind, v_status, v_run, v_equiv)
    returning id into v_new;

    for x in select * from jsonb_array_elements(p_inputs) loop
        insert into claim_inputs (claim_version_id, input_observation_id, input_claim_version_id, role)
        values (v_new,
                case when x->>'kind' = 'observation'   then (x->>'id')::uuid end,
                case when x->>'kind' = 'claim_version' then (x->>'id')::uuid end,
                coalesce(x->>'role', 'derived_from'));
    end loop;

    if v_status = 'contested' then
        insert into review_items (scope_id, kind, claim_id, details)
        values (p_scope, 'contested', v_claim, jsonb_build_object('claim_version', v_new))
        on conflict do nothing;
    end if;

    if v_old is not null then
        perform invalidate_dependents(p_claim_version_id => v_old);
    end if;

    return v_new;
end $$;

-- Läufe, deren Eingaben transitiv an Beobachtungen des Schlüssels hängen
create function erasure_affected_runs(p_key uuid) returns table (run_id uuid)
language sql stable as $$
    select ri.run_id from derivation_run_inputs ri
      join observations o on o.id = ri.observation_id where o.data_key_id = p_key
    union
    select ri.run_id from derivation_run_inputs ri
      join erasure_affected_versions(p_key) v on v.claim_version_id = ri.claim_version_id
$$;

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

    -- Läufe: Eingaben hängen an gelöschten Daten, und keine nicht betroffene
    -- Version zeigt auf den Lauf
    create temp table _runs on commit drop as
        select a.run_id as id from erasure_affected_runs(r.data_key_id) a
         where not exists (select 1 from claim_versions cv
                            where cv.derivation_run_id = a.run_id
                              and cv.id not in (select id from _erase));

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

    -- vollständig gelöschte Aussagen: Identität (Subjekt) ersetzen
    create temp table _gone on commit drop as
        select c.id from claims c
         where c.id in (select cv.claim_id from claim_versions cv join _erase e on e.id = cv.id)
           and not exists (select 1 from claim_versions cv where cv.claim_id = c.id and cv.erased_at is null);

    update review_items set details = jsonb_build_object('erased', true, 'erasure_request', p_request)
     where details->>'claim_version'  in (select id::text from _erase)
        or details->>'active_version' in (select id::text from _erase)
        or details->>'derivation_run' in (select id::text from _runs)
        or claim_id in (select id from _gone);

    update claims c
       set subject = 'erased:' || gen_random_uuid()::text, conditions = '{}'::jsonb
     where c.id in (select id from _gone) and c.subject not like 'erased:%';

    delete from latent_index li using _erase e where li.claim_version_id = e.id;
    delete from latent_index li using observations o
     where li.observation_id = o.id and o.data_key_id = r.data_key_id;

    -- keine Rückverknüpfung zur Person mehr
    update data_keys set subject_ref = null where id = r.data_key_id;
    update erasure_requests set purged_at = now(), purged_versions = n where id = p_request;
    return n;
end $$;
