-- billing.package_terms_set: staff set a package's price per vehicle per period, its period length and its due days,
-- from an instant.
-- Callers: rada_api (staff with packages_edit).
-- Parameters: p_actor, p_code, p_price_cents (0..10000000), p_period_days (1..366, L7), p_due_days
-- (0..least(p_period_days, 31), L6), p_from_at (null means now; never earlier than now).
-- Raises: RD403 from identity.assert_staff; RD400 from_invalid, amount_invalid, period_invalid; RD404
-- package_not_found; RD409 from_taken (other terms already start at that instant).
-- Invariants:
--  1. Terms are appended, never changed: a period reads the terms in force at its own start, so a running period
--     and every issued invoice keep theirs. A row never starts before it is written (a check on the table).
--  2. Retry-safe: the same terms at the same instant again change nothing.
--  3. Audited. Returns the from_at used, so the panel can say "from each tenant's next period".
create or replace function billing.package_terms_set(p_actor uuid, p_code text, p_price_cents integer,
                                                     p_period_days integer, p_due_days integer,
                                                     p_from_at timestamptz default null)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_from timestamptz := coalesce(p_from_at, now());
begin
    perform identity.assert_staff(p_actor, 'packages_edit');
    if v_from < now() then
        raise exception 'terms start now or later' using errcode = 'RD400', hint = 'from_invalid';
    end if;
    if p_price_cents is null or p_price_cents not between 0 and 10000000 then
        raise exception 'the price is 0..10000000 cents' using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if p_period_days is null or p_period_days not between 1 and 366
       or p_due_days is null or p_due_days not between 0 and least(p_period_days, 31) then
        raise exception 'the period is 1..366 days, due 0..least(period, 31) days after its start'
            using errcode = 'RD400', hint = 'period_invalid';
    end if;
    if not exists (select 1 from billing.packages p where p.code = p_code) then
        raise exception 'no package %', p_code using errcode = 'RD404', hint = 'package_not_found';
    end if;

    insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by)
    values (p_code, v_from, p_price_cents, p_period_days, p_due_days, p_actor)
    on conflict (package_code, from_at) do nothing;
    if not found then
        if exists (select 1 from billing.package_terms t
                   where t.package_code = p_code and t.from_at = v_from and t.price_cents = p_price_cents
                     and t.period_days = p_period_days and t.due_days = p_due_days) then
            return v_from;
        end if;
        raise exception 'other terms for % start at that instant', p_code
            using errcode = 'RD409', hint = 'from_taken';
    end if;

    perform audit.record(p_actor, null, 'billing.package_terms_set', jsonb_build_object(
        'code', p_code, 'from_at', v_from, 'price_cents', p_price_cents, 'period_days', p_period_days,
        'due_days', p_due_days));
    return v_from;
end $$;
