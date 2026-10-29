-- billing.pull_window: the time range the worker's Pull loop asks Safaricom for, per paybill (section 5.2).
-- Callers: rada_worker, every 5 minutes, before pulling each range page by page, storing each page with
-- billing.statement_record, and marking a range stored whole with billing.statement_pulled.
-- Parameters: p_as_of (the end of every range; never later than now()).
-- Raises: RD400 as_of_invalid.
-- Invariants: one row per listed paybill in force, or retired less than 48 hours before p_as_of, so money paid just
-- before a retirement is still verified. No rows while billing.settings.verify_mpesa is off. A range starts at the
-- earlier of the oldest in-flight M-Pesa receipt's paid_at less 5 minutes and the paybill's pulled-through mark less
-- 10 minutes, so a line Safaricom lists late is still pulled, and an outage or a pull that failed part way leaves no
-- gap, whatever order the pages came in. With no mark it starts 47 h 50 m back, since nothing says what was pulled.
-- It never starts more than 47 h 50 m back, inside Pull's 48 hours, nor later than 10 minutes before p_as_of. It
-- reads only in-flight receipts (receipts_in_flight) and each paybill's mark.
create or replace function billing.pull_window(p_as_of timestamptz default now())
returns table(shortcode text, start_at timestamptz, end_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    if p_as_of is null or p_as_of > now() then
        raise exception 'the instant is later than now' using errcode = 'RD400', hint = 'as_of_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if not coalesce((select st.verify_mpesa from billing.settings st), true) then
        return;
    end if;
    return query
    select c.shortcode,
           greatest(p_as_of - interval '47 hours 50 minutes',
                    least(u.first_at - interval '5 minutes',
                          coalesce(m.through_at - interval '10 minutes', p_as_of - interval '47 hours 50 minutes'),
                          p_as_of - interval '10 minutes')),
           p_as_of
    from core.collection_shortcodes c
    cross join lateral (select min(r.paid_at) as first_at
                        from billing.receipts r
                        join payments.payments p on p.id = r.payment_id
                        where r.state in ('unverified', 'pending') and p.shortcode = c.shortcode) u
    left join billing.statement_pulls m on m.shortcode = c.shortcode
    where c.kind = 'paybill' and (c.retired_at is null or c.retired_at > p_as_of - interval '48 hours')
    order by c.shortcode;
end $$;
