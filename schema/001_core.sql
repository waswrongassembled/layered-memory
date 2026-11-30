-- layered-memory: Kernschema (Postgres 16)
-- Primärschlüssel sind global eindeutige UUIDs. Jede Zeile hat scope_id.
-- Kanten dürfen nur auf denselben Scope oder Vorfahren zeigen (ADR-0008),
-- das erzwingt ein Trigger in 002_functions.sql.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Querschnitt: Scopes, Akteure, Schlüssel, Ontologie
-- ---------------------------------------------------------------------------

create table scopes (
    id         uuid primary key default gen_random_uuid(),
    parent_id  uuid references scopes(id),
    kind       text not null check (kind in ('public','org','project','user')),
    name       text not null,
    check ((kind = 'public') = (parent_id is null))
);

create table actors (
    id            uuid primary key default gen_random_uuid(),
    kind          text not null check (kind in ('person','service','model')),
    display_name  text not null
);

-- Verweis auf Datenschlüssel im Keystore, nie der Schlüssel selbst (ADR-0009)
create table data_keys (
    id           uuid primary key default gen_random_uuid(),
    scope_id     uuid not null references scopes(id),
    key_ref      text not null,
    shredded_at  timestamptz
);

-- Ontologie: Begriffe mit Hierarchie (ADR-0004)
create table terms (
    id         text primary key,             -- z. B. 'material.property.thermal_conductivity'
    parent_id  text references terms(id),
    label      text not null,
    unit       text                          -- SI-Einheit, falls Größe
);

-- ---------------------------------------------------------------------------
-- L0: Beobachtungen (append-only, ADR-0001)
-- ---------------------------------------------------------------------------

create table observations (
    id                         uuid primary key default gen_random_uuid(),
    scope_id                   uuid not null references scopes(id),
    kind                       text not null check (kind in (
                                   'measurement',      -- Messwert, Messreihe
                                   'source',           -- Paper, Datensatz, Dokument
                                   'experiment',       -- Versuchsaufbau + Ergebnis
                                   'episode',          -- Agenteninteraktion mit Ergebnis
                                   'human_judgement',  -- Urteil/Korrektur eines Menschen
                                   'retraction'        -- Rückzug/Korrektur einer früheren Beobachtung
                               )),
    term_id                    text references terms(id),
    payload                    jsonb,                  -- öffentlicher Inhalt
    payload_encrypted          bytea,                  -- personenbezogener Inhalt (ADR-0009)
    data_key_id                uuid references data_keys(id),
    blob_ref                   text,                   -- große Rohdaten im Object Store
    conditions                 jsonb not null default '{}'::jsonb,  -- z. B. {"temperature_K": 300}
    uncertainty                jsonb,                  -- z. B. {"sigma": 0.02}
    lineage_key                text not null,          -- Herkunftslinie: Labor/Studie/Instrument (ADR-0007)
    observed_at                timestamptz,            -- wann gemessen/veröffentlicht
    recorded_at                timestamptz not null default now(),
    recorded_by                uuid not null references actors(id),
    supersedes_observation_id  uuid references observations(id),
    target_claim_id            uuid,                   -- menschliches Urteil über eine Aussage
    check (num_nonnulls(payload, payload_encrypted, blob_ref) >= 1 or kind = 'retraction'),
    check (payload_encrypted is null or data_key_id is not null),
    check (kind <> 'retraction' or supersedes_observation_id is not null)
);
create index observations_term on observations (scope_id, term_id);

-- ---------------------------------------------------------------------------
-- Ableiter und Abonnements
-- ---------------------------------------------------------------------------

create table derivers (
    id           uuid primary key default gen_random_uuid(),
    name         text not null,
    version      text not null,
    kind         text not null check (kind in ('rule','computation','model','human','proposal')),
    model_ref    text,
    prompt_hash  text,
    rule_ref     text,
    status       text not null default 'active' check (status in ('shadow','active','retired')),
    unique (name, version)
);

create table subscriptions (
    deriver_id         uuid not null references derivers(id),
    on_event           text not null check (on_event in ('observation','claim')),
    term_id            text not null references terms(id),
    include_subterms   boolean not null default true,
    primary key (deriver_id, on_event, term_id)
);

-- ---------------------------------------------------------------------------
-- L1…Ln: Aussagen, Versionen, Kanten (ADR-0002/0003/0005)
-- ---------------------------------------------------------------------------

-- Logische Aussage = (Begriff, Subjekt, Bedingungen)
create table claims (
    id            uuid primary key default gen_random_uuid(),
    scope_id      uuid not null references scopes(id),
    term_id       text not null references terms(id),
    subject       text not null,                         -- z. B. 'material:Cu'
    conditions    jsonb not null default '{}'::jsonb,
    created_at    timestamptz not null default now(),
    unique (scope_id, term_id, subject, conditions)
);

alter table observations add foreign key (target_claim_id) references claims(id);

create table derivation_runs (
    id                 uuid primary key default gen_random_uuid(),
    scope_id           uuid not null references scopes(id),
    deriver_id         uuid not null references derivers(id),
    input_fingerprint  text not null,
    output             jsonb,
    finished_at        timestamptz not null default now(),
    unique (scope_id, deriver_id, input_fingerprint)
);

create table claim_versions (
    id                 uuid primary key default gen_random_uuid(),
    scope_id           uuid not null references scopes(id),
    claim_id           uuid not null references claims(id),
    version            integer not null,
    value              jsonb not null,
    confidence         numeric(4,3) not null check (confidence between 0 and 1),
    confidence_kind    text not null check (confidence_kind in ('deterministic','calibrated','raw')),
    status             text not null default 'active'
                       check (status in ('active','stale','contested','superseded','retracted')),
    derivation_run_id  uuid not null references derivation_runs(id),
    valid_from         date,
    valid_to           date,
    recorded_at        timestamptz not null default now(),
    superseded_at      timestamptz,
    unique (claim_id, version)
);
create unique index claim_versions_one_current
    on claim_versions (claim_id) where status in ('active','stale','contested');

create table claim_inputs (
    id                      bigint generated always as identity primary key,
    claim_version_id        uuid not null references claim_versions(id),
    input_observation_id    uuid references observations(id),
    input_claim_version_id  uuid references claim_versions(id),
    role                    text not null default 'derived_from'
                            check (role in ('derived_from','supports','contradicts','condition')),
    check (num_nonnulls(input_observation_id, input_claim_version_id) = 1)
);
create index claim_inputs_by_obs   on claim_inputs (input_observation_id)   where input_observation_id is not null;
create index claim_inputs_by_claim on claim_inputs (input_claim_version_id) where input_claim_version_id is not null;
create index claim_inputs_by_cv    on claim_inputs (claim_version_id);

-- ---------------------------------------------------------------------------
-- Schreibpfad für Modelle (ADR-0006)
-- ---------------------------------------------------------------------------

create table proposals (
    id              uuid primary key default gen_random_uuid(),
    scope_id        uuid not null references scopes(id),
    proposed_by     uuid not null references actors(id),
    term_id         text references terms(id),
    subject         text not null,
    conditions      jsonb not null default '{}'::jsonb,
    value           jsonb not null,
    evidence        jsonb not null default '[]'::jsonb,  -- [{"kind":"observation","id":...,"role":"supports"}]
    status          text not null default 'pending'
                    check (status in ('pending','accepted','rejected','needs_review')),
    check_results   jsonb not null default '[]'::jsonb,
    created_at      timestamptz not null default now(),
    decided_at      timestamptz,
    resulting_claim_version_id uuid references claim_versions(id)
);

-- ---------------------------------------------------------------------------
-- Ereignisse, Jobs, Prüfwarteschlange
-- ---------------------------------------------------------------------------

create table outbox_events (
    id            bigint generated always as identity primary key,
    scope_id      uuid not null references scopes(id),
    kind          text not null,   -- 'observation_added', 'claim_version_added'
    ref_id        uuid not null,
    term_id       text,
    created_at    timestamptz not null default now(),
    processed_at  timestamptz
);
create index outbox_unprocessed on outbox_events (id) where processed_at is null;

create table jobs (
    id               bigint generated always as identity primary key,
    scope_id         uuid not null references scopes(id),
    deriver_id       uuid not null references derivers(id),
    target_claim_id  uuid references claims(id),
    trigger_ref      uuid,
    reason           text not null check (reason in ('new_input','invalidated','rollout','audit')),
    depth            integer not null default 0,
    status           text not null default 'queued'
                     check (status in ('queued','running','done','failed')),
    created_at       timestamptz not null default now()
);
create index jobs_queued on jobs (depth, id) where status = 'queued';

create table review_items (
    id                uuid primary key default gen_random_uuid(),
    scope_id          uuid not null references scopes(id),
    kind              text not null check (kind in (
                          'contested','evidence_needed','missed_dependency','ungrounded',
                          'proposal','shadow_diff','audit_diff','human_judgement_needed')),
    claim_id          uuid references claims(id),
    proposal_id       uuid references proposals(id),
    details           jsonb not null default '{}'::jsonb,
    status            text not null default 'open' check (status in ('open','resolved','dismissed')),
    created_at        timestamptz not null default now()
);
create unique index review_items_one_open on review_items (kind, claim_id)
    where status = 'open' and claim_id is not null;

-- ---------------------------------------------------------------------------
-- Releases: eingefrorene, zitierbare Stände (ADR-0012)
-- ---------------------------------------------------------------------------

create table releases (
    id          uuid primary key default gen_random_uuid(),
    scope_id    uuid not null references scopes(id),
    label       text not null,
    created_at  timestamptz not null default now(),
    created_by  uuid not null references actors(id)
);

create table release_members (
    release_id        uuid not null references releases(id),
    claim_version_id  uuid not null references claim_versions(id),
    primary key (release_id, claim_version_id)
);

-- ---------------------------------------------------------------------------
-- Caches (ADR-0010). In Produktion pgvector statt real[].
-- ---------------------------------------------------------------------------

create table latent_index (
    id                 uuid primary key default gen_random_uuid(),
    scope_id           uuid not null references scopes(id),
    model_ref          text not null,
    claim_version_id   uuid references claim_versions(id),
    observation_id     uuid references observations(id),
    input_fingerprint  text not null,
    vector             real[] not null,
    created_at         timestamptz not null default now(),
    check (num_nonnulls(claim_version_id, observation_id) = 1)
);
