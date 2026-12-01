-- layered-memory: Wertvertrag je Begriff (ADR-0015, Schwachstelle 5)
--   1. Bedingungen kanonisieren: bestimmt die Identität einer Aussage
--      (z. B. Stichtag → Jahr, 26,85 °C → 300 K, "300.0" → 300).
--   2. Gleichheit von Werten: exact | relative (Toleranz) | set.
--      Gilt für Early Cutoff (ADR-0014) und den Schattenvergleich.
-- Semantischer Rückzug (Punkt 3 des ADR) folgt mit Domäne 2.
--
-- Drift: Bei relativer Toleranz wird gegen den Anker der Gleichwertigkeits-
-- kette verglichen (die Version, aus der Abhängige zuletzt wirklich
-- gerechnet wurden), nicht gegen die direkte Vorgängerin. Sonst summieren
-- sich viele kleine Änderungen unbemerkt zu einer großen.

create table unit_conversions (
    unit        text primary key,
    base_unit   text not null,
    factor      numeric not null,
    offset_base numeric not null default 0   -- Basiswert = Wert * factor + offset_base
);

insert into unit_conversions (unit, base_unit, factor, offset_base) values
    ('K',   'K',  1,       0),
    ('Cel', 'K',  1,       273.15),
    ('m',   'm',  1,       0),
    ('km',  'm',  1000,    0),
    ('ft',  'm',  0.3048,  0),
    ('m2',  'm2', 1,       0),
    ('km2', 'm2', 1000000, 0),
    ('ha',  'm2', 10000,   0);

create table term_contracts (
    term_id         text primary key references terms(id),
    -- Schlüssel der Bedingung → Regel, z. B.
    --   {"point_in_time": {"op": "year", "unless": "precision"},
    --    "temperature":   {"op": "quantity", "unit": "K", "digits": 2},
    --    "pressure_bar":  {"op": "number", "digits": 3}}
    condition_rules jsonb not null default '{}'::jsonb,
    value_equality  text not null default 'exact'
                    check (value_equality in ('exact', 'relative', 'set')),
    value_path      text[],          -- relative: Pfad zur Zahl; set: Pfad zum Array (null = ganzer Wert)
    tolerance       numeric check (tolerance >= 0),
    version         integer not null default 1,
    updated_at      timestamptz not null default now(),
    check (value_equality <> 'relative' or (tolerance is not null and value_path is not null))
);

alter table term_contracts   enable row level security;
alter table unit_conversions enable row level security;
create policy read_all on term_contracts   for select to lm_reader using (true);
create policy read_all on unit_conversions for select to lm_reader using (true);
grant select on term_contracts, unit_conversions to lm_reader;

-- ---------------------------------------------------------------------------
-- Bedingungen kanonisieren. Ohne Vertrag unverändert. Idempotent.
-- ---------------------------------------------------------------------------
create function canonical_conditions(p_term text, p_conditions jsonb) returns jsonb
language plpgsql stable set search_path = public, pg_temp as $$
declare
    v_rules jsonb;
    v_out   jsonb := coalesce(p_conditions, '{}'::jsonb);
    k       text;
    rule    jsonb;
    v       jsonb;
    conv    unit_conversions;
    amt     numeric;
    digits  integer;
begin
    select condition_rules into v_rules from term_contracts where term_id = p_term;
    if v_rules is null then
        return v_out;
    end if;
    for k, rule in select * from jsonb_each(v_rules) loop
        v := v_out -> k;
        continue when v is null or jsonb_typeof(v) = 'null';
        continue when rule ? 'unless' and v_out ? (rule->>'unless');
        digits := coalesce((rule->>'digits')::integer, 6);
        case rule->>'op'
        when 'year' then
            v_out := jsonb_set(v_out, array[k], to_jsonb(left(v #>> '{}', 4)));
        when 'number' then
            amt := (v #>> '{}')::numeric;
            v_out := jsonb_set(v_out, array[k], to_jsonb(trim_scale(round(amt, digits))));
        when 'quantity' then
            if jsonb_typeof(v) <> 'object' or not (v ? 'amount' and v ? 'unit') then
                raise exception 'Bedingung %.% braucht {amount, unit}, ist %', p_term, k, v;
            end if;
            select * into conv from unit_conversions where unit = v->>'unit';
            if conv.unit is null then
                raise exception 'unbekannte Einheit % in %.%', v->>'unit', p_term, k;
            elsif conv.base_unit <> rule->>'unit' then
                raise exception 'Einheit % passt nicht zu % in %.%', v->>'unit', rule->>'unit', p_term, k;
            end if;
            amt := (v->>'amount')::numeric * conv.factor + conv.offset_base;
            v_out := jsonb_set(v_out, array[k], jsonb_build_object(
                         'amount', trim_scale(round(amt, digits)), 'unit', conv.base_unit));
        else
            raise exception 'unbekannte Regel % für %.%', rule->>'op', p_term, k;
        end case;
    end loop;
    return v_out;
end $$;

-- ---------------------------------------------------------------------------
-- Sind zwei Werte nach Vertrag gleich? p_anchor ist der Bezugswert
-- (Toleranz relativ zu ihm).
-- ---------------------------------------------------------------------------
create function values_equivalent(p_term text, p_anchor jsonb, p_value jsonb) returns boolean
language plpgsql stable set search_path = public, pg_temp as $$
declare
    c term_contracts;
    x numeric;
    y numeric;
    a jsonb;
    b jsonb;
begin
    if p_anchor is null or p_value is null then
        return p_anchor is not distinct from p_value;
    end if;
    select * into c from term_contracts where term_id = p_term;
    if c.term_id is null or c.value_equality = 'exact' then
        return p_anchor = p_value;
    elsif c.value_equality = 'set' then
        a := case when c.value_path is null then p_anchor else p_anchor #> c.value_path end;
        b := case when c.value_path is null then p_value  else p_value  #> c.value_path end;
        if jsonb_typeof(a) <> 'array' or jsonb_typeof(b) <> 'array' then
            return a = b;
        end if;
        return (c.value_path is null or (p_anchor #- c.value_path) = (p_value #- c.value_path))
           and not exists (select e from jsonb_array_elements(a) e
                           except select e from jsonb_array_elements(b) e)
           and not exists (select e from jsonb_array_elements(b) e
                           except select e from jsonb_array_elements(a) e);
    else
        if (p_anchor #- c.value_path) <> (p_value #- c.value_path) then
            return false;   -- andere Felder (Einheit, Stichtag …) exakt
        end if;
        x := (p_anchor #>> c.value_path)::numeric;
        y := (p_value  #>> c.value_path)::numeric;
        if x is null or y is null then
            return x is not distinct from y;
        end if;
        return abs(y - x) <= c.tolerance * abs(x);
    end if;
end $$;

-- Anker einer Version: erste Version der Gleichwertigkeitskette rückwärts
create function equivalence_anchor(p_claim_version uuid) returns uuid
language sql stable as $$
    with recursive back(id, equivalent_to) as (
        select id, equivalent_to from claim_versions where id = p_claim_version
      union all
        select cv.id, cv.equivalent_to from claim_versions cv join back on cv.id = back.equivalent_to
    )
    select id from back where equivalent_to is null
$$;

-- ---------------------------------------------------------------------------
-- Schattenvergleich nach Vertrag (ersetzt 008)
-- ---------------------------------------------------------------------------
create or replace function record_shadow_result(
    p_scope uuid, p_term text, p_subject text, p_conditions jsonb,
    p_deriver derivers, p_run uuid, p_value jsonb, p_status text
) returns void language plpgsql as $$
declare
    v_cond   jsonb := canonical_conditions(p_term, p_conditions);
    v_claim  uuid;
    v_cv     uuid;
    v_value  jsonb;
    v_status text;
begin
    select c.id into v_claim from claims c
     where c.scope_id = p_scope and c.term_id = p_term and c.subject = p_subject
       and c.conditions = v_cond;
    if v_claim is not null then
        select cv.id, cv.value into v_cv, v_value from claim_versions cv
         where cv.claim_id = v_claim and cv.status in ('active','stale','contested');
    end if;
    if v_cv is not null then
        v_status := effective_status(v_cv);
    end if;
    if v_cv is null or not values_equivalent(p_term, v_value, p_value) or v_status <> p_status then
        insert into review_items (scope_id, kind, claim_id, details)
        values (p_scope, 'shadow_diff', v_claim, jsonb_build_object(
                    'shadow_deriver', p_deriver.name || '@' || p_deriver.version,
                    'derivation_run', p_run,
                    'subject', p_subject, 'term', p_term,
                    'shadow_value', p_value, 'shadow_status', p_status,
                    'active_version', v_cv, 'active_value', v_value, 'active_status', v_status))
        on conflict do nothing;
    end if;
end $$;

-- ---------------------------------------------------------------------------
-- Neue Version schreiben (ersetzt 008): Bedingungen kanonisiert, Gleichheit
-- nach Vertrag gegen den Anker der Kette.
-- ---------------------------------------------------------------------------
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
        raise exception 'Aussage ohne Eingaben ist nicht erlaubt (ADR-0006/0007)';
    end if;
    select * into d from derivers where id = p_deriver_id;
    if d.id is null then
        raise exception 'unbekannter Ableiter %', p_deriver_id;
    elsif d.status = 'retired' then
        raise exception 'Ableiter %@% ist stillgelegt', d.name, d.version;
    end if;
    v_cond := canonical_conditions(p_term, p_conditions);

    v_status := case when exists (select 1 from jsonb_array_elements(p_inputs) e
                                  where e->>'role' = 'contradicts')
                     then 'contested' else 'active' end;

    insert into derivation_runs (scope_id, deriver_id, input_fingerprint, output)
    values (p_scope, p_deriver_id, input_fingerprint(p_inputs), p_value)
    on conflict (scope_id, deriver_id, input_fingerprint) do nothing;
    select id into v_run from derivation_runs
     where scope_id = p_scope and deriver_id = p_deriver_id
       and input_fingerprint = input_fingerprint(p_inputs);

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
        -- ADR-0014/0015: gleichwertig nach Vertrag (gegen den Anker) und gleicher Status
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
