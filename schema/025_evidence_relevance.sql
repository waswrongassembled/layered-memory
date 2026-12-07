-- layered-memory: relevance of cited evidence (weakness 1, roadmap M8,
-- ADR-0027).
--
-- evaluate_proposal (schema/002) checked that evidence exists and is
-- visible, not that it says what the proposal claims. For terms whose
-- contract sets `evidence_check`:
--   1. every evidence entry carries a locator {"path": [...], "quote": "..."}
--      and the quote occurs in that field of the cited observation payload
--      or claim version value (case and whitespace ignored);
--   2. an independent checker (a deriver other than the proposing actor)
--      has rated every evidence entry in `evidence_verdicts`; one
--      `not_supports` rejects the proposal, a missing verdict sends it to
--      review;
--   3. a proposer whose decided proposals were rejected more than 30 % of
--      the time (at least 5 decided) always goes to review.
-- Terms without the flag keep the checks of schema/002 unchanged.

alter table term_contracts add column if not exists evidence_check boolean not null default false;

create table if not exists evidence_verdicts (
    proposal_id     uuid not null references proposals(id),
    evidence_index  integer not null check (evidence_index >= 0),
    checker_id      uuid not null references derivers(id),
    verdict         text not null check (verdict in ('supports', 'not_supports')),
    details         jsonb not null default '{}'::jsonb,
    created_at      timestamptz not null default now(),
    primary key (proposal_id, evidence_index, checker_id)
);
alter table evidence_verdicts enable row level security;
create policy scope_read on evidence_verdicts for select to lm_reader
    using (proposal_id in (select id from proposals));
grant select on evidence_verdicts to lm_reader;

create or replace view proposer_error_rate with (security_invoker = true) as
select proposed_by,
       count(*) filter (where status in ('accepted', 'rejected'))       as decided,
       count(*) filter (where status = 'rejected')                      as rejected,
       round(count(*) filter (where status = 'rejected')::numeric
             / nullif(count(*) filter (where status in ('accepted', 'rejected')), 0), 3) as error_rate
  from proposals group by proposed_by;

create or replace function norm_text(p text) returns text
language sql immutable as $$ select lower(regexp_replace(coalesce(p, ''), '\s+', ' ', 'g')) $$;

-- Does the locator of one evidence entry point at a field that contains the quote?
create or replace function evidence_located(p_evidence jsonb) returns boolean
language plpgsql stable as $$
declare
    v_doc   jsonb;
    v_path  text[];
    v_quote text := p_evidence #>> '{locator,quote}';
begin
    if p_evidence->'locator' is null or jsonb_typeof(p_evidence #> '{locator,path}') <> 'array'
       or length(norm_text(v_quote)) < 3 then
        return false;
    end if;
    select array_agg(x) into v_path from jsonb_array_elements_text(p_evidence #> '{locator,path}') x;
    v_doc := case p_evidence->>'kind'
        when 'observation'   then (select payload from observations   where id = (p_evidence->>'id')::uuid)
        when 'claim_version' then (select value   from claim_versions where id = (p_evidence->>'id')::uuid)
    end;
    return v_doc is not null and position(norm_text(v_quote) in norm_text(v_doc #>> v_path)) > 0;
end $$;

create or replace function evaluate_proposal(p_proposal uuid, p_deriver uuid) returns text
language plpgsql as $$
declare
    p          proposals;
    checks     jsonb := '[]'::jsonb;
    ok         boolean := true;
    review     text;
    e          jsonb;
    i          integer := 0;
    v_scope    uuid;
    v_new      uuid;
    v_lineages integer;
    v_check    boolean;
    v_verdict  text;
    v_rate     proposer_error_rate;
begin
    select * into p from proposals where id = p_proposal for update;

    -- 1. evidence present
    if jsonb_array_length(p.evidence) = 0 then
        checks := checks || '[{"check":"evidence_present","ok":false}]'; ok := false;
    else
        checks := checks || '[{"check":"evidence_present","ok":true}]';
    end if;

    -- 2. term exists in the ontology
    if p.term_id is null or not exists (select 1 from terms where id = p.term_id) then
        checks := checks || '[{"check":"term_known","ok":false}]'; ok := false;
    else
        checks := checks || '[{"check":"term_known","ok":true}]';
    end if;

    -- 3. every cited piece of evidence exists and is visible from the scope
    for e in select * from jsonb_array_elements(p.evidence) loop
        v_scope := case e->>'kind'
            when 'observation'   then (select scope_id from observations   where id = (e->>'id')::uuid)
            when 'claim_version' then (select scope_id from claim_versions where id = (e->>'id')::uuid)
        end;
        if v_scope is null or v_scope not in (select scope_ancestors(p.scope_id)) then
            checks := checks || jsonb_build_array(jsonb_build_object(
                'check','evidence_resolvable','ok',false,'id',e->>'id'));
            ok := false;
        end if;
    end loop;

    -- 4. relevance (schema/025): location and independent verdict per evidence
    select coalesce(evidence_check, false) into v_check from term_contracts where term_id = p.term_id;
    if coalesce(v_check, false) then
        for e in select * from jsonb_array_elements(p.evidence) loop
            if not evidence_located(e) then
                checks := checks || jsonb_build_array(jsonb_build_object(
                    'check','evidence_located','ok',false,'index',i));
                ok := false;
            end if;
            select case when bool_or(verdict = 'not_supports') then 'not_supports'
                        when bool_or(verdict = 'supports') then 'supports' end
              into v_verdict
              from evidence_verdicts v join derivers d on d.id = v.checker_id
             where v.proposal_id = p_proposal and v.evidence_index = i;
            if v_verdict = 'not_supports' then
                checks := checks || jsonb_build_array(jsonb_build_object(
                    'check','evidence_supports','ok',false,'index',i));
                ok := false;
            elsif v_verdict is null then
                checks := checks || jsonb_build_array(jsonb_build_object(
                    'check','evidence_supports','ok',null,'index',i));
                review := coalesce(review, 'evidence_unchecked');
            end if;
            i := i + 1;
        end loop;
        select * into v_rate from proposer_error_rate where proposed_by = p.proposed_by;
        if v_rate.decided >= 5 and v_rate.error_rate > 0.3 then
            checks := checks || jsonb_build_array(jsonb_build_object(
                'check','proposer_error_rate','value',v_rate.error_rate,'ok',false));
            review := coalesce(review, 'proposer_error_rate');
        end if;
    end if;

    -- 5. independent lineages (warning, not exclusion)
    select count(distinct o.lineage_key) into v_lineages
      from jsonb_array_elements(p.evidence) ev
      join observations o on o.id = (ev->>'id')::uuid
     where ev->>'kind' = 'observation';
    checks := checks || jsonb_build_array(jsonb_build_object(
        'check','independent_lineages','value',v_lineages,'ok',v_lineages >= 2));

    if not ok then
        update proposals set status = 'rejected', check_results = checks, decided_at = now()
         where id = p_proposal;
        return 'rejected';
    end if;

    if v_lineages < 2 then
        review := coalesce(review, 'thin_evidence');
    end if;
    if review is not null then
        update proposals set status = 'needs_review', check_results = checks where id = p_proposal;
        insert into review_items (scope_id, kind, proposal_id, details)
        values (p.scope_id, 'proposal', p_proposal, jsonb_build_object('reason', review));
        return 'needs_review';
    end if;

    v_new := record_claim_version(p.scope_id, p.term_id, p.subject, p.conditions, p_deriver,
                                  p.value, 0.5, 'raw', p.evidence);
    update proposals set status = 'accepted', check_results = checks, decided_at = now(),
                         resulting_claim_version_id = v_new
     where id = p_proposal;
    return 'accepted';
end $$;
