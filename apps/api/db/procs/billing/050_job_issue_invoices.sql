-- billing.job_issue_invoices: open each newly tracking tenant's account with its trial, then decide each due account's
-- next boundary, a period start or a mark inside a long period (sections 3, 6.1).
-- Callers: rada_worker, every 15 minutes; repeat while opened + decided + set_aside reaches p_limit.
-- Parameters: p_limit (1..50 accounts a pass, opened and decided together), p_as_of (the instant boundaries are judged
-- due at; never later than now()).
-- Raises: RD400 limit_invalid, as_of_invalid; RD409 paybill_unset (a boundary is due and no paybill is advertised, so
-- nothing is issued without a way to pay); RD409 account_no_taken (twenty draws found no free account number).
-- Invariants:
--  1. Accounts open only once billing_from has passed, for tenants with a device link by p_as_of and no account. The
--     insert does nothing on a conflict, so a second worker skips the tenant: under READ COMMITTED its next statement
--     sees the winner's committed account and ends the draw. The trial runs from the later of the first link's day
--     and billing_from's day; with trial_days 0 the first period starts at the next midnight. Opening reads nothing of
--     the tenant's but its first link, so it has no handler, and each of its failures fails the pass: no free number
--     (platform-wide), or a winner that has not committed within the lock cap (invariant 2), when the second
--     worker's insert ends with 55P03 and its next run finds the account.
--  2. An account is due when day_start(coalesce(next_mark_on, next_starts_on)) + issue_settle <= p_as_of, read as that
--     day being at most day_of(p_as_of - issue_settle), on accounts_due. Due accounts are taken oldest boundary first,
--     for update skip locked, skipping any set aside until its retry_at. Each decides one boundary in its own
--     subtransaction, and counts only once it ends. A lock waits at most 1s (the function's lock_timeout, restored
--     when it returns). One that meets a held lock or a deadlock is rolled back alone and skipped: no error row and
--     not counted, so the page comes back short, the repeat stops, and the next run takes it again. One that raises
--     anything else is rolled back alone and set aside with job issue, retried after an hour, doubling to a day. That
--     write waits under the same cap, so a staff set_aside_clear holding the row past it fails the pass. A cancel is
--     never caught. Nothing it calls has an exception handler, so a page opens at most 50 subtransactions.
--  3. A period start where the tenant is not active at 00:00 is a skip that runs to the first later midnight it is
--     active, otherwise through the last day the run may decide; a skipped tail grows instead. Otherwise the period
--     freezes billing.period_terms (basic, audited, when the chosen package has no terms by then), and its invoice
--     carries billing.lines_for: advance lines on the new period, arrears on the tail.
--  4. A mark of the tail billable period decides nothing while the tenant is not active there: only next_mark_on
--     moves. Otherwise, when billing.cut_due holds (a choice promised as an upgrade at or before this mark, still
--     above the tail by rank and daily price), the run cuts the tail back to the mark, and each invoice with lines for
--     it gets the system's period_cut note of floor(amount * days cut / days billed) over those lines, capped at what
--     is not yet credited. Without an upgrade, the additions from billing.lines_for get an invoice due mark + due_days,
--     and block_from moves to the mark.
--  5. An invoice's reminder steps on or before its issue day are marked sent, and billing.account_settle runs last. The
--     issued notice, for what billing.owed_by says is due by the invoice's due date, goes only while the invoice is
--     still open and the account's next boundary is after day_of(p_as_of), so a catch-up sends one SMS, for the newest.
--  6. decided counts boundaries decided (a period written or grown, a mark passed or decided); issued counts invoices.
create or replace function billing.job_issue_invoices(p_limit integer default 50, p_as_of timestamptz default now())
returns table(opened integer, decided integer, issued integer, set_aside integer)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
set lock_timeout = '1s'
as $$
declare
    s billing.settings;
    v_paybill text;
    v_last date;
    v_tenant uuid;
    v_first timestamptz;
    v_t0 date;
    v_no text;
    v_try integer;
    v_rows integer;
    v_acc billing.accounts;
    v_tail billing.periods;
    v_status text;
    v_b date;
    v_end date;
    v_terms record;
    v_chosen text;
    v_lines billing.preview_line_t[];
    v_inv_period uuid;
    v_due date;
    v_step integer;
    v_invoice uuid;
    v_next_mark date;
    v_credit record;
    v_credited bigint;
    v_hint text;
    v_opened integer := 0;
    v_decided integer := 0;
    v_issued integer := 0;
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
    select * into s from billing.settings;
    select c.shortcode into v_paybill from core.collection_shortcodes c where c.advertised;
    v_last := billing.day_of(p_as_of - s.issue_settle);

    if s.billing_from is not null and s.billing_from <= p_as_of then
        for v_tenant, v_first in
            select d.tenant_id, min(d.effective_from)
            from fleet.vehicle_devices d
            where d.effective_from <= p_as_of
              and not exists (select 1 from billing.accounts a where a.tenant_id = d.tenant_id)
            group by d.tenant_id
            order by min(d.effective_from), d.tenant_id
            limit p_limit
        loop
            v_t0 := greatest(billing.day_of(v_first), billing.day_of(s.billing_from));
            v_try := 0;
            loop
                v_try := v_try + 1;
                if v_try > 20 then
                    raise exception 'no free account number' using errcode = 'RD409', hint = 'account_no_taken';
                end if;
                v_no := (10000 + floor(random() * 90000))::integer::text;
                v_no := v_no || billing.damm_digit(v_no)::text;
                insert into billing.accounts(tenant_id, account_no, next_starts_on)
                values (v_tenant, v_no, case when s.trial_days > 0 then v_t0 else billing.day_of(p_as_of) + 1 end)
                on conflict do nothing;
                get diagnostics v_rows = row_count;
                exit when v_rows = 1 or exists (select 1 from billing.accounts a where a.tenant_id = v_tenant);
            end loop;
            continue when v_rows = 0;
            if s.trial_days > 0 then
                insert into billing.periods(tenant_id, starts_on, ends_on, kind)
                values (v_tenant, v_t0, v_t0 + s.trial_days, 'trial');
                update billing.accounts a set next_starts_on = v_t0 + s.trial_days where a.tenant_id = v_tenant;
            end if;
            perform audit.record(null, v_tenant, 'billing.account_opened',
                                 jsonb_build_object('account_no', v_no, 'trial_from',
                                                    case when s.trial_days > 0 then v_t0 end,
                                                    'first_start', (select a.next_starts_on from billing.accounts a
                                                                    where a.tenant_id = v_tenant)));
            v_opened := v_opened + 1;
        end loop;
    end if;

    for v_tenant in
        select a.tenant_id
        from billing.accounts a
        where coalesce(a.next_mark_on, a.next_starts_on) <= v_last
          and not exists (select 1 from billing.account_errors e where e.tenant_id = a.tenant_id and e.retry_at > now())
        order by coalesce(a.next_mark_on, a.next_starts_on), a.tenant_id
        limit p_limit - v_opened
        for update of a skip locked
    loop
        if v_paybill is null then
            raise exception 'no paybill is advertised' using errcode = 'RD409', hint = 'paybill_unset';
        end if;
        begin
            select * into v_acc from billing.accounts a where a.tenant_id = v_tenant;
            select * into v_tail from billing.periods p where p.tenant_id = v_tenant and p.ends_on = v_acc.next_starts_on;
            v_lines := '{}';
            v_invoice := null;

            if v_acc.next_mark_on is null then
                v_b := v_acc.next_starts_on;
                v_status := tenancy.status_at(v_tenant, billing.day_start(v_b));
                if v_status is distinct from 'active' then
                    select min(c.d) into v_end
                    from (select billing.day_of(l.from_at - interval '1 microsecond') + 1 as d
                          from tenancy.tenant_status_log l
                          where l.tenant_id = v_tenant and l.status = 'active'
                            and l.from_at > billing.day_start(v_b) and l.from_at <= billing.day_start(v_last)) c
                    where tenancy.status_at(v_tenant, billing.day_start(c.d)) = 'active';
                    v_end := coalesce(v_end, v_last + 1);
                    if v_tail.kind = 'skipped' then
                        update billing.periods p set ends_on = v_end where p.id = v_tail.id;
                    else
                        insert into billing.periods(tenant_id, starts_on, ends_on, kind, skip_reason)
                        values (v_tenant, v_b, v_end, 'skipped',
                                case when v_status = 'closed' then 'tenant_closed' else 'tenant_suspended' end);
                    end if;
                    update billing.accounts a set next_starts_on = v_end, next_mark_on = null, block_from = null
                    where a.tenant_id = v_tenant;
                    perform audit.record(null, v_tenant, 'billing.period_skipped',
                                         jsonb_build_object('starts_on', v_b, 'ends_on', v_end, 'status', v_status));
                else
                    select * into v_terms from billing.period_terms(v_tenant, v_b);
                    v_chosen := billing.subscription_at(v_tenant, billing.day_start(v_b));
                    if v_chosen is distinct from v_terms.package_code and v_chosen is not null then
                        perform audit.record(null, v_tenant, 'billing.package_fallback',
                                             jsonb_build_object('package', v_chosen, 'starts_on', v_b,
                                                                'billed', v_terms.package_code));
                    end if;
                    v_lines := array(select l from billing.lines_for(v_tenant, v_b) l);
                    insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents,
                                                due_days, period_days, mark_days, features)
                    values (v_tenant, v_b, v_b + v_terms.period_days, 'billable', v_terms.package_code,
                            v_terms.unit_price_cents, v_terms.due_days, v_terms.period_days, v_terms.mark_days,
                            v_terms.features)
                    returning id into v_inv_period;
                    update billing.accounts a
                    set next_starts_on = v_b + v_terms.period_days, block_from = v_b,
                        next_mark_on = case when 2 * v_terms.mark_days <= v_terms.period_days
                                            then v_b + v_terms.mark_days end
                    where a.tenant_id = v_tenant;
                    v_due := v_b + v_terms.due_days;
                    perform audit.record(null, v_tenant, 'billing.period_opened',
                                         jsonb_build_object('period_id', v_inv_period, 'starts_on', v_b,
                                                            'package', v_terms.package_code,
                                                            'unit_price_cents', v_terms.unit_price_cents));
                end if;
            else
                v_b := v_acc.next_mark_on;
                v_next_mark := case when v_b + 2 * v_tail.mark_days <= v_tail.ends_on then v_b + v_tail.mark_days end;
                if tenancy.status_at(v_tenant, billing.day_start(v_b)) is distinct from 'active' then
                    update billing.accounts a set next_mark_on = v_next_mark where a.tenant_id = v_tenant;
                    perform audit.record(null, v_tenant, 'billing.mark_passed', jsonb_build_object('mark_on', v_b));
                elsif billing.cut_due(v_tenant, v_b) then
                    update billing.periods p set ends_on = v_b, cut_reason = 'upgrade' where p.id = v_tail.id;
                    update billing.accounts a set next_starts_on = v_b, next_mark_on = null where a.tenant_id = v_tenant;
                    perform 1
                    from billing.invoices i
                    where i.tenant_id = v_tenant
                      and exists (select 1 from billing.invoice_lines l where l.invoice_id = i.id and l.period_id = v_tail.id)
                    order by i.id
                    for update;
                    v_credited := 0;
                    for v_credit in
                        select i.id,
                               least(sum(floor(l.amount_cents::numeric * (v_tail.ends_on - v_b) / (l.to_on - l.from_on))),
                                     i.total_cents - i.credited_cents)::bigint as amount_cents
                        from billing.invoices i
                        join billing.invoice_lines l on l.invoice_id = i.id and l.period_id = v_tail.id
                                                     and l.to_on > v_b
                        where i.tenant_id = v_tenant
                        group by i.id, i.total_cents, i.credited_cents
                        order by i.id
                    loop
                        if v_credit.amount_cents > 0 then
                            perform billing.credit_add(v_credit.id, v_tenant, v_credit.amount_cents, 'period_cut', null);
                            v_credited := v_credited + v_credit.amount_cents;
                        end if;
                    end loop;
                    perform audit.record(null, v_tenant, 'billing.period_cut',
                                         jsonb_build_object('period_id', v_tail.id, 'cut_on', v_b,
                                                            'was_ends_on', v_tail.ends_on,
                                                            'credited_cents', v_credited));
                else
                    v_lines := array(select l from billing.lines_for(v_tenant, v_b) l);
                    update billing.accounts a set block_from = v_b, next_mark_on = v_next_mark
                    where a.tenant_id = v_tenant;
                    v_inv_period := v_tail.id;
                    v_due := v_b + least(v_tail.due_days, 31);
                    perform audit.record(null, v_tenant, 'billing.mark_decided',
                                         jsonb_build_object('period_id', v_tail.id, 'mark_on', v_b));
                end if;
            end if;

            if cardinality(v_lines) > 0 then
                select max(d.step) into v_step
                from unnest(s.reminder_days) d(step)
                where (case when d.step <= 0 then v_due else greatest(v_due, billing.day_of(now())) end) + d.step
                      <= billing.day_of(now());
                insert into billing.invoices(tenant_id, period_id, boundary_on, number, due_on, total_cents, reminded_step)
                values (v_tenant, v_inv_period, v_b,
                        'RD-' || to_char(v_b, 'YYYY') || '-' || lpad(nextval('billing.invoice_numbers')::text, 6, '0'),
                        v_due, (select sum(l.amount_cents) from unnest(v_lines) l), coalesce(v_step, -32))
                returning id into v_invoice;
                insert into billing.invoice_lines(invoice_id, tenant_id, vehicle_id, plate, period_id, kind,
                                                  package_code, from_on, to_on, amount_cents)
                select v_invoice, v_tenant, l.vehicle_id, l.plate,
                       case when l.kind = 'arrears' then v_tail.id else v_inv_period end,
                       l.kind, l.package_code, l.from_on, l.to_on, l.amount_cents
                from unnest(v_lines) l;
                perform audit.record(null, v_tenant, 'billing.invoice_issued',
                                     jsonb_build_object('invoice_id', v_invoice, 'boundary_on', v_b,
                                                        'total_cents', (select i.total_cents from billing.invoices i
                                                                        where i.id = v_invoice),
                                                        'lines', cardinality(v_lines)));
                perform core.events_append('account:' || v_tenant::text, 'billing.invoice_issued',
                                           jsonb_build_object('tenant_id', v_tenant, 'invoice_id', v_invoice));
            end if;

            perform billing.account_settle(v_tenant);
            if v_invoice is not null
               and (select i.status from billing.invoices i where i.id = v_invoice) = 'open'
               and (select coalesce(a.next_mark_on, a.next_starts_on) from billing.accounts a
                    where a.tenant_id = v_tenant) > billing.day_of(p_as_of) then
                perform alerts.notify_members(v_tenant, null, 'billing_manage', 'billing.invoice_issued',
                                              jsonb_build_object('account', v_acc.account_no,
                                                                 'amount_cents', billing.owed_by(v_tenant, v_due),
                                                                 'due_on', to_char(v_due, 'YYYY-MM-DD'),
                                                                 'paybill', v_paybill),
                                              'invoice:' || v_invoice::text || ':issued', 'info', interval '7 days');
            end if;
            delete from billing.account_errors e where e.tenant_id = v_tenant and e.job = 'issue';
            v_decided := v_decided + 1;
            v_issued := v_issued + (v_invoice is not null)::integer;
        exception when lock_not_available or deadlock_detected then
            null;
        when others then
            get stacked diagnostics v_hint = pg_exception_hint;
            insert into billing.account_errors as e (tenant_id, job, sqlstate, hint, retry_at)
            values (v_tenant, 'issue', SQLSTATE, left(nullif(v_hint, ''), 200), now() + interval '1 hour')
            on conflict (tenant_id, job) do update
            set sqlstate = excluded.sqlstate, hint = excluded.hint,
                attempts = least(e.attempts + 1, 1000000), last_at = now(),
                retry_at = now() + least(interval '1 hour' * power(2, least(e.attempts, 5)), interval '1 day');
            v_set_aside := v_set_aside + 1;
        end;
    end loop;
    return query select v_opened, v_decided, v_issued, v_set_aside;
end $$;
