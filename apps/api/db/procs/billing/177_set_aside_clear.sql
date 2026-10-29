-- billing.set_aside_clear: staff retry a set-aside account or collection payment now, after a fix.
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_kind (account_issue, account_remind, account_verify or payment, as set_aside_list shows it),
-- p_ref (its ref: the tenant id or the payment id).
-- Raises: RD403 from identity.assert_staff; RD400 kind_invalid, ref_invalid.
-- Invariants:
--  1. Deleting the error rows is the whole retry: the jobs skip an account or payment only while it has one, so the
--     next pass takes it again, and a failure sets it aside afresh.
--  2. An account's rows go together, whichever job's row is named: every billing job (issue, remind, verify) skips
--     the account while any of its rows waits, so clearing one alone would retry nothing.
--  3. Retry-safe: clearing what is not set aside changes nothing and is not audited. A clear is audited once, with
--     every row it cleared.
create or replace function billing.set_aside_clear(p_actor uuid, p_kind text, p_ref text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_ref uuid;
    v_cleared jsonb;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if p_kind is null or p_kind not in ('account_issue', 'account_remind', 'account_verify', 'payment') then
        raise exception 'the kind is account_issue, account_remind, account_verify or payment'
            using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if p_ref is null or p_ref !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        raise exception 'the ref is a uuid' using errcode = 'RD400', hint = 'ref_invalid';
    end if;
    v_ref := p_ref::uuid;

    if p_kind = 'payment' then
        with d as (delete from billing.intake_errors i where i.payment_id = v_ref
                   returning i.sqlstate, i.hint, i.attempts)
        select jsonb_agg(jsonb_build_object('sqlstate', d.sqlstate, 'hint', d.hint, 'attempts', d.attempts))
        into v_cleared from d;
    else
        with d as (delete from billing.account_errors e where e.tenant_id = v_ref
                   returning e.job, e.sqlstate, e.hint, e.attempts)
        select jsonb_agg(jsonb_build_object('job', d.job, 'sqlstate', d.sqlstate, 'hint', d.hint,
                                            'attempts', d.attempts) order by d.job)
        into v_cleared from d;
    end if;
    if v_cleared is not null then
        perform audit.record(p_actor, case when p_kind <> 'payment' then v_ref end, 'billing.set_aside_clear',
                             jsonb_build_object('kind', p_kind, 'ref', v_ref, 'cleared', v_cleared));
    end if;
end $$;
