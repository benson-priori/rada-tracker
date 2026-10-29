-- billing.set_aside_list: what the billing jobs set aside: accounts (billing.account_errors) and collection payments
-- (billing.intake_errors), with the code and hint, the attempts and when the next retry is due (security's R2).
-- Callers: rada_api (staff with customers_view).
-- Parameters: p_actor, p_after_kind and p_after_ref (keyset: the last row of the page before, both or neither),
-- p_limit (1..100).
-- Raises: RD403 from identity.assert_staff; RD400 filter_invalid (an unknown kind, a ref that is not a uuid, or one
-- of the pair alone), limit_invalid.
-- Invariants: read-only. One row per job that set a thing aside: kinds account_issue, account_remind and
-- account_verify (the ref is the tenant id; a tenant can have several), then payment (the payment id); within a kind,
-- by ref. Each table is paged before the two are merged.
create or replace function billing.set_aside_list(p_actor uuid, p_after_kind text default null,
                                                  p_after_ref text default null, p_limit integer default 50)
returns setof billing.set_aside_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_after uuid;
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    if (p_after_kind is null) <> (p_after_ref is null)
       or p_after_kind not in ('account_issue', 'account_remind', 'account_verify', 'payment')
       or p_after_ref !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
        raise exception 'the cursor is a kind (account_issue, account_remind, account_verify or payment) '
                        'and a uuid, or neither'
            using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100 then
        raise exception 'the limit is 1..100' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    v_after := p_after_ref::uuid;
    return query
    select s.kind, s.id::text, s.sqlstate, s.hint, s.attempts, s.first_at, s.retry_at
    from ((select 'account_' || e.job as kind, e.tenant_id as id, e.sqlstate, e.hint, e.attempts, e.first_at,
                  e.retry_at
           from billing.account_errors e
           where p_after_kind is null or ('account_' || e.job, e.tenant_id) > (p_after_kind, v_after)
           order by 1, 2
           limit p_limit)
          union all
          (select 'payment'::text, i.payment_id, i.sqlstate, i.hint, i.attempts, i.first_at, i.retry_at
           from billing.intake_errors i
           where p_after_kind is null or p_after_kind <> 'payment' or i.payment_id > v_after
           order by i.payment_id
           limit p_limit)) s
    order by s.kind, s.id
    limit p_limit;
end $$;
