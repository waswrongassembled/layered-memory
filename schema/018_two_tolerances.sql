-- layered-memory: two tolerances in the value contract (open-questions #23,
-- ADR-0022)
--   cutoff_tolerance     when a new value counts as equivalent for early
--                        cutoff (formerly `tolerance`; dependents are carried
--                        forward instead of recomputed)
--   agreement_tolerance  when two observed values support each other instead
--                        of contradicting (supports/contradicts)
-- One tolerance for both broke the loss-free check: a lenient agreement
-- tolerance is harmless, a lenient cutoff tolerance lets dependents keep
-- values computed from slightly different inputs.

alter table term_contracts rename column tolerance to cutoff_tolerance;
alter table term_contracts
    add column agreement_tolerance numeric check (agreement_tolerance >= 0),
    add constraint agreement_needs_path
        check (agreement_tolerance is null or value_path is not null);

create or replace function values_equivalent(p_term text, p_anchor jsonb, p_value jsonb) returns boolean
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
            return false;
        end if;
        x := (p_anchor #>> c.value_path)::numeric;
        y := (p_value  #>> c.value_path)::numeric;
        if x is null or y is null then
            return x is not distinct from y;
        end if;
        return abs(y - x) <= c.cutoff_tolerance * abs(x);
    end if;
end $$;

-- Do two observed values agree (supports) under the term's agreement tolerance?
-- Without agreement_tolerance: exact equality.
create function values_agree(p_term text, p_a jsonb, p_b jsonb) returns boolean
language plpgsql stable set search_path = public, pg_temp as $$
declare
    c term_contracts;
    x numeric;
    y numeric;
begin
    select * into c from term_contracts where term_id = p_term;
    if c.term_id is null or c.agreement_tolerance is null then
        return p_a is not distinct from p_b;
    end if;
    x := (p_a #>> c.value_path)::numeric;
    y := (p_b #>> c.value_path)::numeric;
    if x is null or y is null then
        return p_a is not distinct from p_b;
    end if;
    return x = y or (x <> 0 and abs(y - x) <= c.agreement_tolerance * abs(x));
end $$;
