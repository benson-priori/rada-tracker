-- billing.job_verify_receipts: decide each unverified M-Pesa receipt from the stored statement, or from its 48 hours
-- running out (sections 5.2, 6.6).
-- Callers: rada_worker, after each pull; repeat while verified + failed + set_aside reaches p_limit.
-- Parameters: p_limit (1..50 accounts a pass); p_as_of (the instant the 48 hours are judged at; never later than
-- now()).
-- Raises: RD400 limit_invalid, as_of_invalid.
-- Returns: verified and failed count receipts, set_aside accounts. Each account taken decides at least one receipt
-- unless its receipts changed since the pick, so the repeat rule never stops while a full page remains, except after
-- a skip (invariant 5), whose account the next run takes again.
-- Invariants:
--  1. Nothing is decided while billing.settings.verify_mpesa is off: a receipt left unverified from before waits for
--     it to come back on, and no money is believed by this job without the statement.
--  2. Accounts are taken first, oldest decided receipt first, for update skip locked, skipping any a billing job set
--     aside until its retry_at; then their unverified receipts in id order (section 5.3's order). It reads only
--     in-flight receipts (receipts_in_flight) and their lines by TransID, and locks no payment row. It takes a line's
--     lock only when no one holds it (skip locked), so it never waits on billing.statement_record.
--  3. A paying line (billing.statement_pays) of the receipt's TransID with its payment's shortcode, its amount and its
--     account text (billing.account_text on both sides) makes it active, verified_by pull, and the account settles.
--     The account text chose the tenant, so a receipt that names another account than the statement never verifies,
--     and raises a security alert whose payload names the receipt, TransID and paybill, never the payer's text. A
--     confirmation raises payment_reference_mismatch (high): a forged or tampered one got past the webhook guard. A
--     staff entry (source manual) raises collection_reference_mismatch (medium) with its recorder: mistyped or
--     misdirected, and security's playbook looks for the same recorder again. A paying line that differs in the
--     shortcode or amount, or in the account text, or a line a later pull disagreed with, holds it as
--     unverified_failed. Any other line decides nothing. With no deciding line 48 hours after its paid_at, it is held
--     as unverified_failed. Each failure keeps why on the receipt (unverified_why) and is audited with it: mismatch,
--     reference, conflict, not_a_payment or no_line. A receipt decided by its line marks that line with its payment
--     when no pull has, so a confirmation that came after the line's last pull leaves statement_lines_unmatched. A
--     line skipped as locked stays there, and the check still reads it right.
--  4. A receipt whose payment was reversed is left for billing.job_apply_receipts to unwind.
--  5. Each account is its own subtransaction, and counts only once it ends. A lock waits at most 1s (the function's
--     lock_timeout, restored when it returns). One that meets a held lock or a deadlock is rolled back alone and
--     skipped: no error row and not counted. One that raises anything else is rolled back alone and set aside with
--     job verify, retried after an hour, doubling to a day. That write waits under the same cap, so a staff
--     set_aside_clear holding the row past it fails the pass. A cancel is never caught. Nothing it calls has an
--     exception handler, so a page opens at most 50 subtransactions. Lines are kept whatever happens here, so a
--     receipt skipped or set aside is decided by its line later.
create or replace function billing.job_verify_receipts(p_limit integer default 50, p_as_of timestamptz default now())
returns table(verified integer, failed integer, set_aside integer)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
set lock_timeout = '1s'
as $$
declare
    v_tenant uuid;
    v_r record;
    v_why text;
    v_hint text;
    v_ok integer;
    v_bad integer;
    v_verified integer := 0;
    v_failed integer := 0;
    v_set_aside integer := 0;
begin
    if p_limit is null or p_limit not between 1 and 50 then
        raise exception 'the limit is 1..50' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_as_of is null or p_as_of > now() then
        raise exception 'the instant is later than now' using errcode = 'RD400', hint = 'as_of_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if not coalesce((select st.verify_mpesa from billing.settings st), true) then
        return query select 0, 0, 0;
        return;
    end if;

    for v_tenant in
        select a.tenant_id
        from (select r.tenant_id, min(r.paid_at) as first_at
              from billing.receipts r
              join payments.payments p on p.id = r.payment_id and p.state = 'collection'
              where r.state = 'unverified'
                and (r.paid_at <= p_as_of - interval '48 hours'
                     or exists (select 1 from billing.statement_lines sl
                                where sl.trans_id = r.reference
                                  and (sl.conflict_at is not null or billing.statement_pays(sl.kind))))
              group by r.tenant_id) d
        join billing.accounts a on a.tenant_id = d.tenant_id
        where not exists (select 1 from billing.account_errors e where e.tenant_id = a.tenant_id and e.retry_at > now())
        order by d.first_at, a.tenant_id
        limit p_limit
        for update of a skip locked
    loop
        begin
            v_ok := 0;
            v_bad := 0;
            for v_r in
                select r.id, r.reference, r.amount_cents, r.paid_at, r.payment_id, r.recorded_by, p.source,
                       p.shortcode, p.state as payment_state,
                       sl.trans_id is not null as has_line, sl.shortcode as line_shortcode,
                       sl.amount_cents as line_cents, sl.conflict_at, billing.statement_pays(sl.kind) as pays,
                       billing.account_text(sl.bill_ref) = billing.account_text(r.account_ref) as same_ref
                from billing.receipts r
                join payments.payments p on p.id = r.payment_id
                left join billing.statement_lines sl on sl.trans_id = r.reference
                where r.tenant_id = v_tenant and r.state = 'unverified'
                order by r.id
                for update of r
            loop
                v_why := case
                    when v_r.payment_state <> 'collection' then null
                    when v_r.conflict_at is not null then 'conflict'
                    when v_r.pays and (v_r.line_shortcode is distinct from v_r.shortcode
                                       or v_r.line_cents is distinct from v_r.amount_cents) then 'mismatch'
                    when v_r.pays and v_r.same_ref then 'match'
                    when v_r.pays then 'reference'
                    when v_r.paid_at > p_as_of - interval '48 hours' then null
                    when v_r.has_line then 'not_a_payment'
                    else 'no_line' end;
                if v_why is not null and v_r.has_line then
                    update billing.statement_lines sl set payment_id = v_r.payment_id
                    where sl.trans_id in (select l.trans_id from billing.statement_lines l
                                          where l.trans_id = v_r.reference and l.payment_id is null
                                          for update skip locked);
                end if;
                if v_why = 'match' then
                    update billing.receipts r
                    set state = 'active', verified_by = 'pull', verified_at = now(), version = r.version + 1
                    where r.id = v_r.id;
                    v_ok := v_ok + 1;
                elsif v_why is not null then
                    update billing.receipts r
                    set state = 'held', hold_reason = 'unverified_failed', unverified_why = v_why,
                        version = r.version + 1
                    where r.id = v_r.id;
                    perform audit.record(null, v_tenant, 'billing.receipt_unverified_failed',
                                         jsonb_build_object('receipt', v_r.id, 'trans_id', v_r.reference,
                                                            'why', v_why));
                    if v_why = 'reference' and v_r.source = 'manual' then
                        perform core.security_alert('collection_reference_mismatch', 'medium', v_r.shortcode,
                                                    jsonb_build_object('receipt', v_r.id, 'trans_id', v_r.reference,
                                                                       'shortcode', v_r.shortcode,
                                                                       'recorded_by', v_r.recorded_by));
                    elsif v_why = 'reference' then
                        perform core.security_alert('payment_reference_mismatch', 'high', v_r.shortcode,
                                                    jsonb_build_object('receipt', v_r.id, 'trans_id', v_r.reference,
                                                                       'shortcode', v_r.shortcode));
                    end if;
                    v_bad := v_bad + 1;
                end if;
            end loop;
            if v_ok > 0 then
                perform billing.account_settle(v_tenant);
            end if;
            delete from billing.account_errors e where e.tenant_id = v_tenant and e.job = 'verify';
            v_verified := v_verified + v_ok;
            v_failed := v_failed + v_bad;
        exception when lock_not_available or deadlock_detected then
            null;
        when others then
            get stacked diagnostics v_hint = pg_exception_hint;
            insert into billing.account_errors as e (tenant_id, job, sqlstate, hint, retry_at)
            values (v_tenant, 'verify', SQLSTATE, left(nullif(v_hint, ''), 200), now() + interval '1 hour')
            on conflict (tenant_id, job) do update
            set sqlstate = excluded.sqlstate, hint = excluded.hint,
                attempts = least(e.attempts + 1, 1000000), last_at = now(),
                retry_at = now() + least(interval '1 hour' * power(2, least(e.attempts, 5)), interval '1 day');
            v_set_aside := v_set_aside + 1;
        end;
    end loop;
    return query select v_verified, v_failed, v_set_aside;
end $$;
