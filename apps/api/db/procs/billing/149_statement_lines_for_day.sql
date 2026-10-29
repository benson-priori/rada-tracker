-- billing.statement_lines_for_day: one Nairobi day of Rada's stored paybill statement, by TransID, for finance to
-- compare with Rada's M-Pesa money (billing.mpesa_receipts_for_day) and to record a missed confirmation from
-- (sections 5.9 and 5.10).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_day (today or up to 366 days ago), p_after_trans_id (keyset: the last TransID of the page
-- before, or null), p_limit (1..500).
-- Raises: RD403 from identity.assert_staff; RD400 day_invalid, limit_invalid.
-- Invariants: the day is the line's trx_at on the Nairobi calendar (billing.day_start), as for the receipts, so the
-- two lists cover the same transactions. pays says whether the line's type is a payment (billing.statement_pays);
-- payment_id is null while no collection payment of its TransID exists, which is what statement_unmatched_1h counts.
-- The payer-typed account text arrives neutralised (core.display_text). Reads one day by statement_lines_by_time.
create or replace function billing.statement_lines_for_day(p_actor uuid, p_day date,
                                                           p_after_trans_id text default null,
                                                           p_limit integer default 500)
returns table(trans_id text, shortcode text, amount_cents bigint, trx_at timestamptz, bill_ref text, kind text,
              pays boolean, pulled_at timestamptz, conflict_at timestamptz, payment_id uuid)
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
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    return query
    select sl.trans_id, sl.shortcode, sl.amount_cents, sl.trx_at, core.display_text(sl.bill_ref), sl.kind,
           billing.statement_pays(sl.kind), sl.pulled_at, sl.conflict_at, sl.payment_id
    from billing.statement_lines sl
    where sl.trx_at >= billing.day_start(p_day) and sl.trx_at < billing.day_start(p_day + 1)
      and (p_after_trans_id is null or sl.trans_id > p_after_trans_id)
    order by sl.trans_id
    limit p_limit;
end $$;
