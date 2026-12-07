-- layered-memory: lineage gate only when a claim drops below the minimum
-- (finding M8, ADR-0026; amends schema/023).
--
-- schema/023 opened `evidence_needed` for every new version below the
-- minimum, also for findings that never had more than one lineage. In
-- domain 3 that put 346 of 496 findings into the review queue on creation.
-- The testbed plan asks for findings with only one lineage *left*: the
-- previous version had at least the minimum, the new one has fewer.
--
-- The previous version's count includes ancestors that are no longer
-- current: they were current when it was written, and a retraction that
-- superseded them since is exactly what caused the drop.

create or replace function supporting_lineages(p_claim_version_id uuid, p_current_only boolean)
returns integer language sql stable as $$
    with recursive reach(cv_id) as (
        select p_claim_version_id
      union
        select ci.input_claim_version_id
          from reach r
          join claim_inputs ci on ci.claim_version_id = r.cv_id
         where ci.input_claim_version_id is not null
           and ci.role not in ('contradicts', 'condition')
    )
    select count(distinct o.lineage_key)::integer
      from reach r
      join claim_inputs ci on ci.claim_version_id = r.cv_id
                          and ci.input_observation_id is not null
                          and ci.role not in ('contradicts', 'condition')
      join observations o on o.id = ci.input_observation_id
     where not p_current_only or observation_is_current(o.id)
$$;

create or replace function supporting_lineages(p_claim_version_id uuid) returns integer
language sql stable as $$ select supporting_lineages(p_claim_version_id, true) $$;

create or replace function check_min_lineages() returns trigger
language plpgsql as $$
declare
    v_min   integer;
    v_prev  uuid;
    v_n     integer;
    v_was   integer;
begin
    if new.status not in ('active', 'contested') then
        return null;
    end if;
    select tc.min_lineages into v_min
      from claims c join term_contracts tc on tc.term_id = c.term_id
     where c.id = new.claim_id;
    if v_min is null then
        return null;
    end if;
    select id into v_prev from claim_versions
     where claim_id = new.claim_id and version < new.version
     order by version desc limit 1;
    if v_prev is null then
        return null;
    end if;
    v_n := supporting_lineages(new.id);
    if v_n >= v_min then
        return null;
    end if;
    v_was := supporting_lineages(v_prev, false);
    if v_was >= v_min then
        insert into review_items (scope_id, kind, claim_id, details)
        values (new.scope_id, 'evidence_needed', new.claim_id,
                jsonb_build_object('claim_version', new.id, 'supporting_lineages', v_n,
                                   'previous_lineages', v_was, 'min_lineages', v_min))
        on conflict do nothing;
    end if;
    return null;
end $$;
