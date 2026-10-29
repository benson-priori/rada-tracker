-- billing.receipts_held_list: the receipts held for staff, oldest first, for finance to assign or refund.
-- Callers: rada_api (staff with customers_view).
-- Parameters: p_actor, p_after_received_at and p_after_id (keyset: the last row of the page before, or null for the
-- first page), p_limit (1..100).
-- Raises: RD403 from identity.assert_staff; RD400 limit_invalid.
-- Invariants: paged in the database on receipts_held (received_at, id). Each row is billing.receipt_row, so the
-- payer-typed account text and payer arrive neutralised while the stored row keeps the raw text. A fare paid
-- into Rada's paybill waits here, never credited to a tenant or a trip by itself.
create or replace function billing.receipts_held_list(p_actor uuid, p_after_received_at timestamptz default null,
                                                      p_after_id uuid default null, p_limit integer default 50)
returns setof billing.receipt_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    if p_limit is null or p_limit not between 1 and 100 then
        raise exception 'the limit is 1..100' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
    select x.*
    from (select r.id, r.received_at from billing.receipts r
          where r.state = 'held'
            and (p_after_received_at is null
                 or (r.received_at, r.id)
                    > (p_after_received_at, coalesce(p_after_id, '00000000-0000-0000-0000-000000000000'::uuid)))
          order by r.received_at, r.id
          limit p_limit) h
    cross join lateral billing.receipt_row(h.id) x
    order by h.received_at, h.id;
end $$;
