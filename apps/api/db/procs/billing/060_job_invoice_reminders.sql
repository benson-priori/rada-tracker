-- billing.job_invoice_reminders: send each due account its latest reminder step, and pause it once an invoice is past
-- grace and Rada's money has drained (section 6.3).
-- Callers: rada_worker, every 30 minutes; repeat while taken reaches p_limit.
-- Parameters: p_limit (1..50 accounts a pass), p_as_of (the instant steps and pauses are judged at; never later than
-- now()).
-- Raises: RD400 limit_invalid, as_of_invalid; RD409 paybill_unset (an account is due and no paybill is advertised, so
-- nothing is sent or paused without a way to pay).
-- Invariants:
--  1. Accounts are taken by next_action_at, for update skip locked, skipping any set aside until its retry_at. Each is
--     its own subtransaction, and its reminder and pause count only once it ends. A lock waits at most 1s (the
--     function's lock_timeout, restored when it returns). One that meets a held lock or a deadlock is rolled back
--     alone and skipped: no error row, not counted in taken, and next_action_at untouched, so the page comes back
--     short, the repeat stops, and the next run takes it again. One that raises anything else is rolled back alone
--     and set aside in billing.account_errors with job remind, its SQLSTATE and hint, retried after an hour,
--     doubling to a day, with next_action_at moved to the retry. That write waits under the same cap, so a staff
--     set_aside_clear holding the row past it fails the pass. A cancel is never caught. Nothing it calls has an
--     exception handler, so a page opens at most 50 subtransactions.
--  2. Reminders follow one invoice per account: the open one due first, then the oldest. Only the latest step due
--     past its reminded_step is sent, and reminded_step jumps to it, so downtime or a later due date gives one SMS
--     and never repeats a step. The template follows the step's sign, and the dedupe key its offset.
--  3. The pause applies once an open invoice is 30 minutes past its pause instant and billing.intake_drained holds at
--     that instant. A payment received before the instant is applied first: settle runs at every receipt activation
--     and every issue, so free credit never sits next to an open invoice, and the drain test covers what is still in
--     flight. It sets restricted_since and restricted_for, with an audit row, the event billing.features_paused and
--     one SMS, keyed by the pause instant, so a second pause on a reopened invoice is sent too. A pause due but
--     blocked is looked at again on the next pass, never on a repeat of this one, so blocked accounts cannot fill page
--     after page.
--  4. billing.account_settle runs last and owns next_action_at and the lift. Each notice's amount is billing.owed_by
--     at the notice's day (section 9).
create or replace function billing.job_invoice_reminders(p_limit integer default 50, p_as_of timestamptz default now())
returns table(taken integer, reminded integer, paused integer, set_aside integer)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
set lock_timeout = '1s'
as $$
declare
    v_days integer[];
    v_paybill text;
    v_tenant uuid;
    v_account billing.accounts;
    v_inv billing.invoices;
    v_step integer;
    v_params jsonb;
    v_pause_for uuid;
    v_pause_at timestamptz;
    v_owed bigint;
    v_blocked boolean;
    v_hint text;
    v_retry timestamptz;
    v_sent integer;
    v_halted integer;
    v_taken integer := 0;
    v_reminded integer := 0;
    v_paused integer := 0;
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
    select s.reminder_days into v_days from billing.settings s;
    select c.shortcode into v_paybill from core.collection_shortcodes c where c.advertised;

    for v_tenant in
        select a.tenant_id
        from billing.accounts a
        where a.next_action_at <= p_as_of
          and not exists (select 1 from billing.account_errors e where e.tenant_id = a.tenant_id and e.retry_at > now())
        order by a.next_action_at, a.tenant_id
        limit p_limit
        for update of a skip locked
    loop
        if v_paybill is null then
            raise exception 'no paybill is advertised' using errcode = 'RD409', hint = 'paybill_unset';
        end if;
        v_taken := v_taken + 1;
        begin
            v_sent := 0;
            v_halted := 0;
            select * into v_account from billing.accounts a where a.tenant_id = v_tenant;
            select * into v_inv
            from billing.invoices i
            where i.tenant_id = v_tenant and i.status = 'open'
            order by i.due_on, i.boundary_on
            limit 1;
            if found then
                select max(d.step) into v_step
                from unnest(v_days) d(step)
                where d.step > v_inv.reminded_step
                  and billing.step_at(v_inv.due_on, v_inv.clock_on, d.step) <= p_as_of;
                if v_step is not null then
                    v_owed := billing.owed_by(v_tenant, greatest(v_inv.due_on, billing.day_of(
                                  billing.step_at(v_inv.due_on, v_inv.clock_on, v_step))));
                    v_params := jsonb_build_object('account', v_account.account_no, 'amount_cents', v_owed,
                                                   'due_on', to_char(v_inv.due_on, 'YYYY-MM-DD'), 'paybill', v_paybill);
                    if v_step > 0 then
                        v_params := v_params || jsonb_build_object('pause_on', to_char(billing.day_of(
                                        billing.pause_at(v_inv.clock_on)), 'YYYY-MM-DD'));
                    end if;
                    perform alerts.notify_members(v_tenant, null, 'billing_manage',
                                                  case when v_step < 0 then 'billing.invoice_due_soon'
                                                       when v_step = 0 then 'billing.invoice_due'
                                                       else 'billing.invoice_overdue' end,
                                                  v_params, 'invoice:' || v_inv.id::text || ':d' || v_step::text,
                                                  'info', interval '7 days');
                    update billing.invoices i set reminded_step = v_step where i.id = v_inv.id;
                    v_sent := 1;
                end if;
            end if;

            v_blocked := false;
            if v_account.restricted_since is null then
                select i.id, billing.pause_at(i.clock_on) into v_pause_for, v_pause_at
                from billing.invoices i
                where i.tenant_id = v_tenant and i.status = 'open'
                  and billing.pause_at(i.clock_on) + interval '30 minutes' <= p_as_of
                order by i.clock_on, i.boundary_on
                limit 1;
                if found and billing.intake_drained(v_tenant, v_pause_at) then
                    v_owed := billing.owed_by(v_tenant, billing.day_of(v_pause_at));
                    update billing.accounts a set restricted_since = p_as_of, restricted_for = v_pause_for
                    where a.tenant_id = v_tenant;
                    perform audit.record(null, v_tenant, 'billing.features_paused',
                                         jsonb_build_object('invoice', v_pause_for, 'pause_at', v_pause_at,
                                                            'owed_cents', v_owed));
                    perform core.events_append('account:' || v_tenant::text, 'billing.features_paused',
                                               jsonb_build_object('tenant_id', v_tenant, 'invoice_id', v_pause_for));
                    perform alerts.notify_members(v_tenant, null, 'billing_manage', 'billing.features_paused',
                                                  jsonb_build_object('account', v_account.account_no,
                                                                     'amount_cents', v_owed, 'paybill', v_paybill),
                                                  'account:' || v_tenant::text || ':paused:' || v_pause_for::text
                                                  || ':' || extract(epoch from p_as_of)::bigint,
                                                  'warning', interval '7 days');
                    v_halted := 1;
                elsif found then
                    v_blocked := true;
                end if;
            end if;

            perform billing.account_settle(v_tenant);
            if v_blocked then
                update billing.accounts a
                set next_action_at = greatest(a.next_action_at, p_as_of + interval '30 minutes')
                where a.tenant_id = v_tenant;
            end if;
            delete from billing.account_errors e where e.tenant_id = v_tenant and e.job = 'remind';
            v_reminded := v_reminded + v_sent;
            v_paused := v_paused + v_halted;
        exception when lock_not_available or deadlock_detected then
            v_taken := v_taken - 1;
        when others then
            get stacked diagnostics v_hint = pg_exception_hint;
            insert into billing.account_errors as e (tenant_id, job, sqlstate, hint, retry_at)
            values (v_tenant, 'remind', SQLSTATE, left(nullif(v_hint, ''), 200), now() + interval '1 hour')
            on conflict (tenant_id, job) do update
            set sqlstate = excluded.sqlstate, hint = excluded.hint,
                attempts = least(e.attempts + 1, 1000000), last_at = now(),
                retry_at = now() + least(interval '1 hour' * power(2, least(e.attempts, 5)), interval '1 day')
            returning e.retry_at into v_retry;
            update billing.accounts a set next_action_at = v_retry where a.tenant_id = v_tenant;
            v_set_aside := v_set_aside + 1;
        end;
    end loop;
    return query select v_taken, v_reminded, v_paused, v_set_aside;
end $$;
