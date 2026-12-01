-- layered-memory: Read-Sets je MCP-Sitzung und betroffene Episoden
-- (Schwachstelle 6, Roadmap M4). Der MCP-Server protokolliert, welche
-- Aussageversionen eine Sitzung gelesen hat. record_episode übernimmt das
-- Read-Set als Kanten. Ändert sich eine gelesene Aussage (neue, nicht
-- gleichwertige Version oder Rückzug), wird die Episode als betroffen
-- vermerkt und per NOTIFY 'episode_affected' gemeldet.
-- Geschrieben wird nur vom Server (Eigentümer-Verbindung), nie über die
-- Leserolle; lm_reader bekommt auf diese Tabellen keine Rechte.

create table mcp_sessions (
    id          uuid primary key default gen_random_uuid(),
    scope_id    uuid not null references scopes(id),
    actor_id    uuid not null references actors(id),
    started_at  timestamptz not null default now()
);

create table session_reads (
    session_id        uuid not null references mcp_sessions(id),
    claim_version_id  uuid not null references claim_versions(id),
    first_read_at     timestamptz not null default now(),
    primary key (session_id, claim_version_id)
);

create table episode_reads (
    episode_observation_id  uuid not null references observations(id),
    claim_version_id        uuid not null references claim_versions(id),
    primary key (episode_observation_id, claim_version_id)
);
create index episode_reads_by_cv on episode_reads (claim_version_id);

create table episode_impacts (
    id                      bigint generated always as identity primary key,
    episode_observation_id  uuid not null references observations(id),
    read_claim_version_id   uuid not null references claim_versions(id),
    new_claim_version_id    uuid not null references claim_versions(id),
    kind                    text not null check (kind in ('changed','retracted')),
    detected_at             timestamptz not null default now(),
    acknowledged_at         timestamptz,
    unique (episode_observation_id, read_claim_version_id, new_claim_version_id)
);

-- Kante Episode → gelesene Aussage nur zum eigenen Scope oder zu Vorfahren (ADR-0008)
create function check_episode_read_scope() returns trigger language plpgsql as $$
declare v_ep uuid; v_cv uuid;
begin
    select scope_id into v_ep from observations where id = new.episode_observation_id;
    select scope_id into v_cv from claim_versions where id = new.claim_version_id;
    if v_cv not in (select scope_ancestors(v_ep)) then
        raise exception 'Episode in % darf nicht von Aussage in % abhängen (ADR-0008)', v_ep, v_cv;
    end if;
    return new;
end $$;

create trigger episode_reads_scope
    before insert on episode_reads
    for each row execute function check_episode_read_scope();

-- Episode aus dem Read-Set der Sitzung anlegen (Read-Set seit der letzten Episode)
create function record_episode(p_session uuid, p_payload jsonb) returns uuid
language plpgsql set search_path = public, pg_temp as $$
declare s mcp_sessions; v_obs uuid;
begin
    select * into s from mcp_sessions where id = p_session;
    if s.id is null then
        raise exception 'unbekannte Sitzung %', p_session;
    end if;
    insert into observations (scope_id, kind, payload, lineage_key, recorded_by, observed_at)
    values (s.scope_id, 'episode', p_payload, 'session:' || p_session, s.actor_id, now())
    returning id into v_obs;
    insert into episode_reads (episode_observation_id, claim_version_id)
    select v_obs, claim_version_id from session_reads where session_id = p_session;
    -- Read-Set gilt je Aufgabe: nach der Episode neu beginnen, sonst hängt
    -- jede spätere Episode an allem, was die Sitzung je gelesen hat
    delete from session_reads where session_id = p_session;
    return v_obs;
end $$;

-- Neue Version einer Aussage: Episoden, die eine Vorgängerversion gelesen
-- haben, sind betroffen, außer die neue Version ist gleichwertig (ADR-0014).
-- Gleichwertige Ketten werden rückwärts verfolgt: Wer v1 gelesen hat, ist
-- betroffen, wenn v3 sich von v2 ≡ v1 unterscheidet.
create function on_claim_version_impacts_episodes() returns trigger
language plpgsql set search_path = public, pg_temp as $$
declare v_prev uuid; v_kind text; n integer;
begin
    if new.status <> 'retracted' and new.equivalent_to is not null then
        return new;
    end if;
    select id into v_prev from claim_versions
     where claim_id = new.claim_id and version = new.version - 1;
    if v_prev is null then
        return new;
    end if;
    v_kind := case when new.status = 'retracted' then 'retracted' else 'changed' end;
    with recursive chain(id) as (
        select v_prev
      union
        select cv.equivalent_to from claim_versions cv join chain on cv.id = chain.id
         where cv.equivalent_to is not null
    )
    insert into episode_impacts (episode_observation_id, read_claim_version_id, new_claim_version_id, kind)
    select er.episode_observation_id, er.claim_version_id, new.id, v_kind
      from episode_reads er join chain on chain.id = er.claim_version_id
    on conflict do nothing;
    get diagnostics n = row_count;
    if n > 0 then
        perform pg_notify('episode_affected', new.claim_id::text);
    end if;
    return new;
end $$;

create trigger claim_versions_episode_impacts
    after insert on claim_versions
    for each row execute function on_claim_version_impacts_episodes();
