-- layered-memory: Lesezugriff nur im eigenen Scope und in Vorfahren (ADR-0008)
-- Die Anwendung setzt je Verbindung: SET app.scope = '<scope-uuid>';
-- Der MCP-Server setzt den Scope aus der Sitzung, nie aus einem Werkzeugparameter.

do $$ begin
    if not exists (select 1 from pg_roles where rolname = 'lm_reader') then
        create role lm_reader nologin;
    end if;
end $$;

create function visible_scopes() returns setof uuid
language sql stable as $$
    select scope_ancestors(nullif(current_setting('app.scope', true), '')::uuid)
$$;

grant usage on schema public to lm_reader;
grant select on scopes, terms, derivers, observations, claims, claim_versions, claim_inputs,
                derivation_runs, proposals, review_items, releases, release_members,
                latent_index, claim_evidence to lm_reader;
grant execute on all functions in schema public to lm_reader;

alter table observations    enable row level security;
alter table claims          enable row level security;
alter table claim_versions  enable row level security;
alter table claim_inputs    enable row level security;
alter table derivation_runs enable row level security;
alter table proposals       enable row level security;
alter table review_items    enable row level security;
alter table releases        enable row level security;
alter table latent_index    enable row level security;

create policy scope_read on observations    for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on claims          for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on claim_versions  for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on derivation_runs for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on proposals       for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on review_items    for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on releases        for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on latent_index    for select to lm_reader using (scope_id in (select visible_scopes()));
create policy scope_read on claim_inputs    for select to lm_reader
    using (exists (select 1 from claim_versions cv
                    where cv.id = claim_version_id and cv.scope_id in (select visible_scopes())));
