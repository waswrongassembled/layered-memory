-- 031: token capabilities (roadmap M11, ADR-0031; security review of M11).
--
-- record_observation writes raw data into the token's scope. Reading is
-- every token's right; writing raw data is not: a token needs the
-- capability 'ingest' (e.g. a CI job of one project). The set of known
-- capabilities is closed by a check constraint.

alter table access_tokens add column capabilities text[] not null default '{}';
alter table access_tokens add constraint access_tokens_capabilities_known
    check (capabilities <@ array['ingest']::text[]);

drop function issue_access_token(uuid, uuid, text, interval);
create function issue_access_token(p_actor uuid, p_scope uuid, p_label text,
                                   p_ttl interval default interval '90 days',
                                   p_capabilities text[] default '{}')
returns text language plpgsql as $$
declare
    v_token text := 'lm_' || replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
begin
    insert into access_tokens (token_hash, actor_id, scope_id, label, expires_at, capabilities)
    values (sha256(convert_to(v_token, 'UTF8')), p_actor, p_scope, p_label,
            case when p_ttl is null then null else now() + p_ttl end, coalesce(p_capabilities, '{}'));
    return v_token;
end $$;

drop function authenticate_token(text);
create function authenticate_token(p_token text)
returns table (token_id uuid, actor_id uuid, scope_id uuid, capabilities text[])
language plpgsql as $$
begin
    return query
    update access_tokens t set last_used_at = now()
     where t.token_hash = sha256(convert_to(coalesce(p_token, ''), 'UTF8'))
       and t.revoked_at is null
       and (t.expires_at is null or t.expires_at > now())
    returning t.id, t.actor_id, t.scope_id, t.capabilities;
end $$;

revoke all on function issue_access_token(uuid, uuid, text, interval, text[]) from public;
revoke all on function authenticate_token(text) from public;
