-- 032: compute the input fingerprint once per write (ADR-0033).
--
-- record_claim_version and retract_claim looked up their derivation run with
-- "input_fingerprint = input_fingerprint(p_inputs)". Whenever the planner
-- chose a sequential scan of derivation_runs (small or freshly loaded
-- table, stale statistics), the SHA-256 over all inputs was computed again
-- for every scanned row. With claims of many inputs (a document grouping
-- of 10,000 pages) every write became slower as runs accumulated. The
-- fingerprint is now computed once into a variable; the bodies are
-- otherwise unchanged copies of the latest definitions (017, 008).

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
    v_fp    text;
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
        raise exception 'a claim without inputs is not allowed (ADR-0006/0007)';
    end if;
    select * into d from derivers where id = p_deriver_id;
    if d.id is null then
        raise exception 'unknown deriver %', p_deriver_id;
    elsif d.status = 'retired' then
        raise exception 'deriver %@% is retired', d.name, d.version;
    end if;
    v_cond := canonical_conditions(p_term, p_conditions);

    v_status := case when exists (select 1 from jsonb_array_elements(p_inputs) e
                                  where e->>'role' = 'contradicts')
                     then 'contested' else 'active' end;

    v_fp := input_fingerprint(p_inputs);  -- once, not per scanned row
    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (p_scope, p_deriver_id, v_fp, p_value)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = p_scope and deriver_id = p_deriver_id
       and input_fingerprint = v_fp;

    -- 017: record the inputs of every run, also in the shadow branch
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
        -- ADR-0014/0015: equivalent by contract (against the anchor) and same status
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

create or replace function retract_claim(p_claim uuid, p_deriver_id uuid, p_inputs jsonb)
returns uuid language plpgsql as $$
declare
    v_fp    text;
    d       derivers;
    v_old   claim_versions;
    v_run   uuid;
    v_new   uuid;
    c       claims;
    x       jsonb;
begin
    if jsonb_array_length(coalesce(p_inputs, '[]'::jsonb)) = 0 then
        raise exception 'a retraction without a reason is not allowed (ADR-0006/0007)';
    end if;
    select * into d from derivers where id = p_deriver_id;
    if d.id is null then
        raise exception 'unknown deriver %', p_deriver_id;
    end if;
    select * into c from claims where id = p_claim;
    select * into v_old from claim_versions
     where claim_id = p_claim and status in ('active','stale','contested') for update;
    if v_old.id is null then
        raise exception 'claim % has no current version', p_claim;
    end if;

    v_fp := input_fingerprint(p_inputs);  -- once, not per scanned row
    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (c.scope_id, p_deriver_id, v_fp, '{"retracted":true}'::jsonb)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = c.scope_id and deriver_id = p_deriver_id
       and input_fingerprint = v_fp;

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
