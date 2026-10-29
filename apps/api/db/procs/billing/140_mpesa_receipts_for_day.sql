-- billing.mpesa_receipts_for_day: one Nairobi day of Rada's M-Pesa money, by TransID, for finance to compare with the
-- paybill statement line by line (section 5.9).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_day (today or up to 366 days ago), p_after_trans_id (keyset: the last TransID of the page
-- before, or null), p_limit (1..500).
-- Raises: RD403 from identity.assert_staff; RD400 day_invalid, limit_invalid.
-- Invariants: billing.mpesa_day is the one definition of the day's rows, so this list and
-- billing.reconciliation_record never disagree. By TransID, not only by totals, so a forged credit cannot cancel out a
-- missed real payment of the same amount. Payer-typed text arrives neutralised.
create or replace function billing.mpesa_receipts_for_day(p_actor uuid, p_day date, p_after_trans_id text default null,
                                                          p_limit integer default 500)
returns setof billing.mpesa_day_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_today date;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    v_today := billing.day_of(now());
    if p_day is null or p_day > v_today or p_day < v_today - 366 then
        raise exception 'the day is today or up to 366 days ago' using errcode = 'RD400', hint = 'day_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 500 then
        raise exception 'the limit is 1..500' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
    select d.* from billing.mpesa_day(p_day) d
    where p_after_trans_id is null or d.trans_id > p_after_trans_id
    order by d.trans_id
    limit p_limit;
end $$;
