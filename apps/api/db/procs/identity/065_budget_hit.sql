-- identity.budget_hit: per-principal per-operating-day action counter; counts the hit when under the limit.
-- Callers: rada_api.
-- Parameters: p_principal (a user id or any uuid the app chooses), p_day (core.operating_day of the request),
-- p_limit (1..1000000).
-- Raises: RD400 limit_invalid.
-- Invariants: the row is locked for update so concurrent requests cannot exceed the limit; count never decreases.
create or replace function identity.budget_hit(p_principal uuid, p_day date, p_limit integer)
returns table(count integer, allowed boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_count integer;
begin
    if p_principal is null or p_day is null or p_limit is null or p_limit not between 1 and 1000000 then
        raise exception 'principal, day and a limit of 1..1000000 are required' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    insert into identity.budget_hits(principal, day, count) values (p_principal, p_day, 0) on conflict do nothing;
    select b.count into v_count from identity.budget_hits b where b.principal = p_principal and b.day = p_day for update;
    if v_count >= p_limit then
        return query select v_count, false;
        return;
    end if;
    update identity.budget_hits b set count = b.count + 1 where b.principal = p_principal and b.day = p_day;
    return query select v_count + 1, true;
end $$;
