-- layered-memory: lineage gate per term (roadmap M8, ADR-0026).
--
-- Testbed plan, domain "science": a supported finding with only one
-- lineage left must fall into the review queue. Generic: a term contract
-- may name a minimum number of independent lineages. A new current claim
-- version of such a term whose supporting lineages are below the minimum
-- opens a review item `evidence_needed`.
--
-- Supporting lineages: distinct lineage_key of the current L0 ancestors
-- reached over edges other than `contradicts` and `condition` (as in
-- claim_evidence, schema/006, but rooted at one version and carried
-- through the recursion, see ADR-0024 for why).
--
-- The check runs as a deferred constraint trigger: record_claim_version
-- inserts the version before its edges, so the edges are only complete at
-- commit.

alter table term_contracts add column if not exists min_lineages integer
    check (min_lineages is null or min_lineages >= 1);

create or replace function supporting_lineages(p_claim_version_id uuid) returns integer
language sql stable as $$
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
     where observation_is_current(o.id)
$$;

create or replace function check_min_lineages() returns trigger
language plpgsql as $$
declare
    v_min   integer;
    v_term  text;
    v_n     integer;
begin
    if new.status not in ('active', 'contested') then
        return null;
    end if;
    select c.term_id, tc.min_lineages into v_term, v_min
      from claims c join term_contracts tc on tc.term_id = c.term_id
     where c.id = new.claim_id;
    if v_min is null then
        return null;
    end if;
    v_n := supporting_lineages(new.id);
    if v_n < v_min then
        insert into review_items (scope_id, kind, claim_id, details)
        values (new.scope_id, 'evidence_needed', new.claim_id,
                jsonb_build_object('claim_version', new.id, 'supporting_lineages', v_n,
                                   'min_lineages', v_min))
        on conflict do nothing;
    end if;
    return null;
end $$;

drop trigger if exists claim_versions_min_lineages on claim_versions;
create constraint trigger claim_versions_min_lineages
    after insert on claim_versions
    deferrable initially deferred
    for each row execute function check_min_lineages();
