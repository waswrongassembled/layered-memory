-- layered-memory: neue Versionen schreiben, Welle abbrechen, Schattenmodus,
-- Aussage zurückziehen (Review 01.12.2026)
--   A4  Abbruch bei unverändertem Wert (ADR-0014)
--   A8  Schattenmodus schreibt keine aktiven Versionen (ADR-0005)
--   A9  retract_claim: Aussage gilt nicht mehr, mit Kanten und Welle
--   C10 record_claim_version schließt keine Jobs mehr (verlorenes Update)

alter table claim_versions
    add column equivalent_to uuid references claim_versions(id);
create unique index claim_versions_equivalent_once
    on claim_versions (equivalent_to) where equivalent_to is not null;

alter table derivers
    add column reads_provenance boolean not null default false,
    add column early_cutoff     boolean not null default true;

alter table derivation_runs
    add column carried_forward boolean not null default false;

-- Status, den eine Version aus ihren Kanten hätte (vor einer Markierung 'stale')
create function effective_status(p_claim_version uuid) returns text
language sql stable as $$
    select case when exists (select 1 from claim_inputs
                              where claim_version_id = p_claim_version and role = 'contradicts')
                then 'contested' else 'active' end
$$;

-- ---------------------------------------------------------------------------
-- A8: Ergebnis eines Schatten-Ableiters nur vergleichen, nie übernehmen
-- ---------------------------------------------------------------------------
create function record_shadow_result(
    p_scope uuid, p_term text, p_subject text, p_conditions jsonb,
    p_deriver derivers, p_run uuid, p_value jsonb, p_status text
) returns void language plpgsql as $$
declare
    v_claim  uuid;
    v_cv     uuid;
    v_value  jsonb;
    v_status text;
begin
    select c.id into v_claim from claims c
     where c.scope_id = p_scope and c.term_id = p_term and c.subject = p_subject
       and c.conditions = coalesce(p_conditions, '{}'::jsonb);
    if v_claim is not null then
        select cv.id, cv.value into v_cv, v_value from claim_versions cv
         where cv.claim_id = v_claim and cv.status in ('active','stale','contested');
    end if;
    if v_cv is not null then
        v_status := effective_status(v_cv);
    end if;
    if v_cv is null or v_value is distinct from p_value or v_status <> p_status then
        insert into review_items (scope_id, kind, claim_id, details)
        values (p_scope, 'shadow_diff', v_claim, jsonb_build_object(
                    'shadow_deriver', p_deriver.name || '@' || p_deriver.version,
                    'derivation_run', p_run,
                    'subject', p_subject, 'term', p_term,
                    'shadow_value', p_value, 'shadow_status', p_status,
                    'active_version', v_cv, 'active_value', v_value, 'active_status', v_status))
        on conflict do nothing;
    end if;
end $$;

-- ---------------------------------------------------------------------------
-- Neue Version schreiben (Worker). Signatur wie in 002.
-- ---------------------------------------------------------------------------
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
    v_claim     uuid;
    v_run       uuid;
    v_old       uuid;
    v_old_value jsonb;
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

    v_status := case when exists (select 1 from jsonb_array_elements(p_inputs) e
                                  where e->>'role' = 'contradicts')
                     then 'contested' else 'active' end;

    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (p_scope, p_deriver_id, input_fingerprint(p_inputs), p_value)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = p_scope and deriver_id = p_deriver_id
       and input_fingerprint = input_fingerprint(p_inputs);

    if d.status = 'shadow' then
        perform record_shadow_result(p_scope, p_term, p_subject, p_conditions, d, v_run,
                                     p_value, v_status);
        return null;
    end if;

    insert into claims (scope_id, term_id, subject, conditions)
    values (p_scope, p_term, p_subject, coalesce(p_conditions, '{}'::jsonb))
    on conflict (scope_id, term_id, subject, conditions) do nothing;
    select id into v_claim from claims
     where scope_id = p_scope and term_id = p_term and subject = p_subject
       and conditions = coalesce(p_conditions, '{}'::jsonb);

    select id, value into v_old, v_old_value from claim_versions
     where claim_id = v_claim and status in ('active','stale','contested')
     for update;
    select coalesce(max(version), 0) + 1 into v_next from claim_versions where claim_id = v_claim;

    if v_old is not null then
        -- ADR-0014: gleicher Wert und gleicher Status → gleichwertig
        if d.early_cutoff and v_old_value = p_value and effective_status(v_old) = v_status then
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

    -- Abhängige werden immer markiert (ADR-0003). Bei gleichwertiger Version
    -- schreibt der Worker sie per carry_forward_claim_version fort, ohne den
    -- Ableiter aufzurufen (ADR-0014).
    if v_old is not null then
        perform invalidate_dependents(p_claim_version_id => v_old);
    end if;

    return v_new;
end $$;

-- ---------------------------------------------------------------------------
-- A9: Aussage zurückziehen. Schreibt eine Version mit Status 'retracted' und
-- den Eingaben, die den Rückzug begründen (z. B. Rückzugsbeobachtungen).
-- Der Wert der Vorversion bleibt zur Nachvollziehbarkeit erhalten.
-- ---------------------------------------------------------------------------
create function retract_claim(p_claim uuid, p_deriver_id uuid, p_inputs jsonb)
returns uuid language plpgsql as $$
declare
    d       derivers;
    v_old   claim_versions;
    v_run   uuid;
    v_new   uuid;
    c       claims;
    x       jsonb;
begin
    if jsonb_array_length(coalesce(p_inputs, '[]'::jsonb)) = 0 then
        raise exception 'Rückzug ohne Begründung ist nicht erlaubt (ADR-0006/0007)';
    end if;
    select * into d from derivers where id = p_deriver_id;
    if d.id is null then
        raise exception 'unbekannter Ableiter %', p_deriver_id;
    end if;
    select * into c from claims where id = p_claim;
    select * into v_old from claim_versions
     where claim_id = p_claim and status in ('active','stale','contested') for update;
    if v_old.id is null then
        raise exception 'Aussage % hat keine aktuelle Version', p_claim;
    end if;

    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (c.scope_id, p_deriver_id, input_fingerprint(p_inputs), '{"retracted":true}'::jsonb)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = c.scope_id and deriver_id = p_deriver_id
       and input_fingerprint = input_fingerprint(p_inputs);

    if d.status = 'shadow' then
        perform record_shadow_result(c.scope_id, c.term_id, c.subject, c.conditions, d, v_run,
                                     '{"retracted":true}'::jsonb, 'retracted');
        return null;
    end if;

    update claim_versions set status = 'superseded', superseded_at = now() where id = v_old.id;
    insert into claim_versions (scope_id, claim_id, version, value, confidence, confidence_kind,
                                status, derivation_run_id)
    select c.scope_id, p_claim, max(version) + 1, v_old.value, v_old.confidence,
           v_old.confidence_kind, 'retracted', v_run
      from claim_versions where claim_id = p_claim
    returning id into v_new;

    for x in select * from jsonb_array_elements(p_inputs) loop
        insert into claim_inputs (claim_version_id, input_observation_id, input_claim_version_id, role)
        values (v_new,
                case when x->>'kind' = 'observation'   then (x->>'id')::uuid end,
                case when x->>'kind' = 'claim_version' then (x->>'id')::uuid end,
                coalesce(x->>'role', 'derived_from'));
    end loop;

    perform invalidate_dependents(p_claim_version_id => v_old.id);
    return v_new;
end $$;

-- ---------------------------------------------------------------------------
-- ADR-0014: Fortschreiben ohne Neuberechnung
-- ---------------------------------------------------------------------------

-- Aktuelle gleichwertige Nachfolgeversion (über equivalent_to vorwärts), sonst null
create function current_equivalent(p_claim_version uuid) returns uuid
language sql stable as $$
    with recursive fwd(id) as (
        select p_claim_version
      union
        select s.id from claim_versions s join fwd on s.equivalent_to = fwd.id
    )
    select f.id from fwd f join claim_versions cv on cv.id = f.id
     where cv.status in ('active','contested')
     limit 1
$$;

-- Darf die aktuelle (stale) Version einer Aussage fortgeschrieben werden?
-- Ja, wenn der Ableiter nur Werte liest und Abbruch erlaubt, keine
-- Beobachtungs-Eingabe überholt ist, jede ersetzte Eingabe eine gleichwertige
-- aktuelle Nachfolgerin hat und mindestens eine Eingabe so ersetzt wurde.
create function can_carry_forward(p_claim uuid) returns boolean
language plpgsql stable as $$
declare
    v_cv       claim_versions;
    d          derivers;
    e          record;
    v_replaced integer := 0;
begin
    select * into v_cv from claim_versions
     where claim_id = p_claim and status in ('active','stale','contested');
    if v_cv.id is null or v_cv.status <> 'stale' then
        return false;
    end if;
    select dv.* into d from derivation_runs dr join derivers dv on dv.id = dr.deriver_id
     where dr.id = v_cv.derivation_run_id;
    if d.reads_provenance or not d.early_cutoff then
        return false;
    end if;
    for e in
        select ci.input_observation_id, iv.id as iv_id, iv.status as iv_status
          from claim_inputs ci
          left join claim_versions iv on iv.id = ci.input_claim_version_id
         where ci.claim_version_id = v_cv.id
    loop
        if e.input_observation_id is not null then
            if not observation_is_current(e.input_observation_id) then
                return false;
            end if;
        elsif e.iv_status in ('active','contested') then
            null;  -- unverändert
        elsif e.iv_status = 'superseded' and current_equivalent(e.iv_id) is not null then
            v_replaced := v_replaced + 1;
        else
            return false;  -- stale, retracted oder echt geändert
        end if;
    end loop;
    return v_replaced > 0;
end $$;

create function carry_forward_claim_version(p_claim uuid) returns uuid
language plpgsql as $$
declare
    v_cv     claim_versions;
    c        claims;
    v_deriver uuid;
    v_inputs jsonb;
    v_new    uuid;
begin
    if not can_carry_forward(p_claim) then
        raise exception 'Aussage % kann nicht fortgeschrieben werden', p_claim;
    end if;
    select * into v_cv from claim_versions where claim_id = p_claim and status = 'stale';
    select * into c from claims where id = p_claim;
    select deriver_id into v_deriver from derivation_runs where id = v_cv.derivation_run_id;

    select jsonb_agg(case
               when ci.input_observation_id is not null then
                   jsonb_build_object('kind','observation','id',ci.input_observation_id,'role',ci.role)
               else
                   jsonb_build_object('kind','claim_version',
                                      'id', coalesce(current_equivalent(ci.input_claim_version_id),
                                                     ci.input_claim_version_id),
                                      'role', ci.role)
           end order by ci.id)
      into v_inputs
      from claim_inputs ci where ci.claim_version_id = v_cv.id;

    v_new := record_claim_version(c.scope_id, c.term_id, c.subject, c.conditions, v_deriver,
                                  v_cv.value, v_cv.confidence, v_cv.confidence_kind, v_inputs);
    update derivation_runs set carried_forward = true
     where id = (select derivation_run_id from claim_versions where id = v_new);
    return v_new;
end $$;
