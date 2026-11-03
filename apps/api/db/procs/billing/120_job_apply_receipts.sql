-- billing.job_apply_receipts: turn each new collection payment into a receipt, and unwind the receipt of each one
-- reversed since, one payment at a time (section 6.2).
-- Callers: rada_worker, every minute; repeat while receipted + unwound + set_aside reaches p_limit.
-- Parameters: p_limit (1..50 payments a pass).
-- Raises: RD400 limit_invalid.
-- Invariants:
--  1. The payments are claimed first, for update skip locked, oldest first, before any account: two workers
--     never take the same payment, and no path locks an account and then a payment row. Only payments in flight
--     are read: a collection with no receipted_at, or a reversed one with receipted_at and no unwound_at
--     (payments_to_receipt, payments_to_unwind), so a pass costs the same after years of history.
--  2. Each payment is its own subtransaction, and counts only once it ends. A lock waits at most 1s (the function's
--     lock_timeout, restored when it returns), so a staff command or a sibling job holding an account delays a pass
--     by at most a second a payment. One that meets a held lock or a deadlock is rolled back alone and skipped: no
--     error row and not counted, so the page comes back short, the repeat stops, and the next run takes it again.
--     One that raises anything else is rolled back alone and set aside in billing.intake_errors with its SQLSTATE
--     and hint, and retried after an hour, doubling to a day; the rest of the page goes on. That write waits under
--     the same cap, so a staff set_aside_clear holding the row past it fails the pass. A cancel is never caught.
--     Nothing it calls has an exception handler, so a page opens at most 50 subtransactions.
--  3. A payment gets at most one receipt (billing.receipt_take, on conflict). receipted counts every receipt made,
--     held and unverified ones included; an active one settles its account at once.
--  4. A reversed payment's receipt gives back what it paid (billing.receipt_release: negative allocations, its
--     invoices open again), becomes reversed and settles its account, with an audit row and the event
--     billing.receipt_reversed, and the payment's unwound_at is set, also when the receipt was already reversed. A
--     receipt refunded in full has nothing to give back and is only marked. A
--     request waiting on it is left alone: its _apply finds it reversed and ends it stale, so this job never locks an
--     approval row.
create or replace function billing.job_apply_receipts(p_limit integer default 50)
returns table(receipted integer, unwound integer, set_aside integer)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
set lock_timeout = '1s'
as $$
declare
    v_pay record;
    v_receipt uuid;
    v_row billing.receipts;
    v_hint text;
    v_made integer;
    v_undone integer;
    v_receipted integer := 0;
    v_unwound integer := 0;
    v_set_aside integer := 0;
begin
    if p_limit is null or p_limit not between 1 and 50 then
        raise exception 'the limit is 1..50' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);

    for v_pay in
        select p.id, p.state
        from payments.payments p
        where ((p.state = 'collection' and p.receipted_at is null)
               or (p.state = 'reversed' and p.receipted_at is not null and p.unwound_at is null))
          and not exists (select 1 from billing.intake_errors e where e.payment_id = p.id and e.retry_at > now())
        order by p.created_at, p.id
        limit p_limit
        for update of p skip locked
    loop
        begin
            v_made := 0;
            v_undone := 0;
            if v_pay.state = 'collection' then
                v_receipt := billing.receipt_take(v_pay.id);
                if v_receipt is not null then
                    v_made := 1;
                    select * into v_row from billing.receipts r where r.id = v_receipt;
                    if v_row.state = 'active' then
                        perform billing.account_settle(v_row.tenant_id);
                    end if;
                end if;
            else
                select r.id into v_receipt from billing.receipts r where r.payment_id = v_pay.id;
                v_row := billing.receipt_lock(v_receipt, null, null);
                if v_row.state <> 'reversed' then
                    if v_row.state = 'active' then
                        perform billing.receipt_release(v_receipt, 'reversal');
                    end if;
                    update billing.receipts r set state = 'reversed', hold_reason = null, version = r.version + 1
                    where r.id = v_receipt;
                    if v_row.state = 'active' then
                        perform billing.account_settle(v_row.tenant_id);
                    end if;
                    perform audit.record(null, v_row.tenant_id, 'billing.receipt_reversed',
                                         jsonb_build_object('receipt', v_receipt, 'trans_id', v_row.reference,
                                                            'was', v_row.state, 'hold_reason', v_row.hold_reason,
                                                            'released', v_row.allocated_cents));
                    perform core.events_append('receipt:' || v_receipt::text, 'billing.receipt_reversed',
                                               jsonb_build_object('receipt_id', v_receipt,
                                                                  'tenant_id', v_row.tenant_id));
                    v_undone := 1;
                end if;
                update payments.payments p set unwound_at = now() where p.id = v_pay.id;
            end if;
            delete from billing.intake_errors e where e.payment_id = v_pay.id;
            v_receipted := v_receipted + v_made;
            v_unwound := v_unwound + v_undone;
        exception when lock_not_available or deadlock_detected then
            null;
        when others then
            get stacked diagnostics v_hint = pg_exception_hint;
            insert into billing.intake_errors as e (payment_id, sqlstate, hint, retry_at)
            values (v_pay.id, SQLSTATE, left(nullif(v_hint, ''), 200), now() + interval '1 hour')
            on conflict (payment_id) do update
            set sqlstate = excluded.sqlstate, hint = excluded.hint, attempts = least(e.attempts + 1, 1000000),
                last_at = now(),
                retry_at = now() + least(interval '1 hour' * power(2, least(e.attempts, 5)), interval '1 day');
            v_set_aside := v_set_aside + 1;
        end;
    end loop;
    return query select v_receipted, v_unwound, v_set_aside;
end $$;
