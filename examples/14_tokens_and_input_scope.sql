-- Example 14: access tokens and the scope of derived claims (schema/027,
-- ADR-0030). Scopes from example 02: public ← org:demo ← project:A / B.

\echo '== Tokens: only the hash is stored, expired and revoked tokens fail'
do $$
declare
    t_ok   text := issue_access_token('00000000-0000-0000-0000-0000000000a1',
                                      '00000000-0000-0000-0000-000000000003', 'example 14');
    t_old  text := issue_access_token('00000000-0000-0000-0000-0000000000a1',
                                      '00000000-0000-0000-0000-000000000003', 'expired', interval '-1 second');
    r      record;
    n      int;
begin
    assert t_ok like 'lm\_%' and length(t_ok) = 67, t_ok;
    assert not exists (select 1 from access_tokens where token_hash::text like '%' || t_ok || '%'
                                                     or label = t_ok), 'plain token stored';
    select * into r from authenticate_token(t_ok);
    assert r.scope_id = '00000000-0000-0000-0000-000000000003', 'scope from token';
    select count(*) into n from authenticate_token(t_old);
    assert n = 0, 'expired token accepted';
    select count(*) into n from authenticate_token('lm_guess');
    assert n = 0, 'unknown token accepted';
    perform revoke_access_token(r.token_id);
    select count(*) into n from authenticate_token(t_ok);
    assert n = 0, 'revoked token accepted';
end $$;

\echo '== lm_reader cannot see tokens or issue them'
do $$ begin
    assert not has_table_privilege('lm_reader', 'access_tokens', 'select'), 'reader reads tokens';
    assert not has_function_privilege('lm_reader', 'issue_access_token(uuid,uuid,text,interval,text[])', 'execute');
end $$;

\echo '== Claim scope = deepest input scope'
insert into observations (id, scope_id, kind, term_id, payload, lineage_key, recorded_by) values
    ('00000000-0000-0000-0014-000000000001', '00000000-0000-0000-0000-000000000001', 'source', 'material',
     '{"entity": "x14", "note": "public fact"}', 'lab:14', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0014-000000000002', '00000000-0000-0000-0000-000000000003', 'source', 'material',
     '{"entity": "x14", "note": "project A note"}', 'agent:14', '00000000-0000-0000-0000-0000000000a1'),
    ('00000000-0000-0000-0014-000000000003', '00000000-0000-0000-0000-000000000004', 'source', 'material',
     '{"entity": "x14", "note": "project B note"}', 'agent:14b', '00000000-0000-0000-0000-0000000000a1');
do $$
declare
    v_err text;
begin
    assert input_scope('[{"kind":"observation","id":"00000000-0000-0000-0014-000000000001"}]')
           = '00000000-0000-0000-0000-000000000001', 'public only';
    assert input_scope('[{"kind":"observation","id":"00000000-0000-0000-0014-000000000001"},
                         {"kind":"observation","id":"00000000-0000-0000-0014-000000000002"}]')
           = '00000000-0000-0000-0000-000000000003', 'public + project A → project A';
    assert input_scope('[]') is null, 'no inputs';
    begin
        perform input_scope('[{"kind":"observation","id":"00000000-0000-0000-0014-000000000002"},
                              {"kind":"observation","id":"00000000-0000-0000-0014-000000000003"}]');
        v_err := 'none';
    exception when others then
        v_err := sqlerrm;
    end;
    assert v_err like 'inputs from scopes that are not on one path%', 'siblings A and B: ' || v_err;
end $$;

\echo '== Full-text index finds payload words'
do $$ begin
    assert (select count(*) from observations
             where jsonb_to_tsvector('english'::regconfig, payload, '["string","numeric"]')
                   @@ to_tsquery('english', 'project & note')) >= 2, 'fts';
end $$;

\echo '== Example 14 passed'
