-- layered-memory: usable MCP server (roadmap M10, ADR-0030).
--
-- 1. Access tokens: the session's actor and scope come from a bearer
--    token, never from a tool parameter or an environment variable that
--    names the scope. Only the SHA-256 of a token is stored; tokens expire
--    and can be revoked. lm_reader can neither read the table nor call the
--    functions (allowlist in examples/99).
-- 2. Scope of a derived claim: the deepest scope among its inputs (all
--    input scopes must lie on one path to the root, otherwise the claim
--    would need an edge across a scope boundary, which check_edge_scope
--    rejects anyway). Lets the same derivers write agent memory into a
--    project scope and world knowledge into public.
-- 3. Full-text indexes for `recall` (E5, ADR-0029): raw observation
--    payloads and claim values, English configuration, strings and numbers.

create table if not exists access_tokens (
    id            uuid primary key default gen_random_uuid(),
    token_hash    bytea not null unique,
    actor_id      uuid not null references actors(id),
    scope_id      uuid not null references scopes(id),
    label         text not null,
    created_at    timestamptz not null default now(),
    expires_at    timestamptz,
    revoked_at    timestamptz,
    last_used_at  timestamptz
);
revoke all on access_tokens from public;

-- Returns the plain token once; only its hash is kept.
create or replace function issue_access_token(p_actor uuid, p_scope uuid, p_label text,
                                              p_ttl interval default interval '90 days')
returns text language plpgsql as $$
declare
    v_token text := 'lm_' || replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
begin
    insert into access_tokens (token_hash, actor_id, scope_id, label, expires_at)
    values (sha256(convert_to(v_token, 'UTF8')), p_actor, p_scope, p_label,
            case when p_ttl is null then null else now() + p_ttl end);
    return v_token;
end $$;

create or replace function authenticate_token(p_token text)
returns table (token_id uuid, actor_id uuid, scope_id uuid)
language plpgsql as $$
begin
    return query
    update access_tokens t set last_used_at = now()
     where t.token_hash = sha256(convert_to(coalesce(p_token, ''), 'UTF8'))
       and t.revoked_at is null
       and (t.expires_at is null or t.expires_at > now())
    returning t.id, t.actor_id, t.scope_id;
end $$;

create or replace function revoke_access_token(p_token_id uuid) returns boolean
language sql as $$
    update access_tokens set revoked_at = now() where id = p_token_id and revoked_at is null
    returning true
$$;

-- Deepest scope among the given scopes; error if they are not on one path.
create or replace function deepest_scope(p_scopes uuid[]) returns uuid
language plpgsql stable as $$
declare
    s uuid;
begin
    if p_scopes is null or cardinality(p_scopes) = 0 then
        return null;
    end if;
    foreach s in array p_scopes loop
        if not exists (select 1 from unnest(p_scopes) x
                        where x not in (select scope_ancestors(s))) then
            return s;
        end if;
    end loop;
    raise exception 'inputs from scopes that are not on one path: %', p_scopes;
end $$;

-- Scope a claim derived from these inputs belongs in ([{kind, id, ...}]).
create or replace function input_scope(p_inputs jsonb) returns uuid
language sql stable as $$
    select deepest_scope(array_agg(distinct s))
      from (select case i->>'kind'
                     when 'observation'   then (select scope_id from observations   where id = (i->>'id')::uuid)
                     when 'claim_version' then (select scope_id from claim_versions where id = (i->>'id')::uuid)
                   end as s
              from jsonb_array_elements(coalesce(p_inputs, '[]'::jsonb)) i) x
     where s is not null
$$;

create index if not exists observations_fts on observations
    using gin (jsonb_to_tsvector('english'::regconfig, payload, '["string","numeric"]'));
create index if not exists claim_versions_fts on claim_versions
    using gin (jsonb_to_tsvector('english'::regconfig, value, '["string","numeric"]'));

-- 4. Proposals from the MCP server: `kind` claim (propose_claim) or
--    contradiction (report_contradiction, against one claim version). A
--    contradiction passes the same checks but always ends in review, never
--    as a new claim version. evaluate_proposal as in schema/025 plus that
--    branch.
alter table proposals add column if not exists kind text not null default 'claim'
    check (kind in ('claim', 'contradiction'));
alter table proposals add column if not exists target_version_id uuid references claim_versions(id);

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
    -- a reported contradiction never changes a claim by itself (schema/027)
    if p.kind = 'contradiction' then
        review := 'contradiction';
    end if;
    if review is not null then
        update proposals set status = 'needs_review', check_results = checks where id = p_proposal;
        insert into review_items (scope_id, kind, proposal_id, details)
        values (p.scope_id, 'proposal', p_proposal,
                jsonb_build_object('reason', review, 'target_version_id', p.target_version_id));
        return 'needs_review';
    end if;

    v_new := record_claim_version(p.scope_id, p.term_id, p.subject, p.conditions, p_deriver,
                                  p.value, 0.5, 'raw', p.evidence);
    update proposals set status = 'accepted', check_results = checks, decided_at = now(),
                         resulting_claim_version_id = v_new
     where id = p_proposal;
    return 'accepted';
end $$;
