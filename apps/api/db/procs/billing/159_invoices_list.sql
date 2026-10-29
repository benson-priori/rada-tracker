-- billing.invoices_list: a tenant's invoices, newest boundary first, a page at a time.
-- Callers: rada_api (members with billing_manage; staff with customers_view).
-- Parameters: p_actor, p_tenant, p_before_boundary_on (keyset: the last boundary of the page before, or null for the
-- first page), p_limit (1..24).
-- Raises: RD403 from billing.assert_billing_reader; RD400 limit_invalid.
-- Invariants: read-only; paged in the database on unique (tenant_id, boundary_on). A tenant with no account yet has
-- an empty list.
create or replace function billing.invoices_list(p_actor uuid, p_tenant uuid, p_before_boundary_on date default null,
                                                 p_limit integer default 24)
returns setof billing.invoice_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform billing.assert_billing_reader(p_actor, p_tenant);
    if p_limit is null or p_limit not between 1 and 24 then
        raise exception 'the limit is 1..24' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
    select (s.x).*
    from (select billing.invoice_row(i) as x
          from billing.invoices i
          where i.tenant_id = p_tenant and (p_before_boundary_on is null or i.boundary_on < p_before_boundary_on)
          order by i.boundary_on desc
          limit p_limit) s
    order by (s.x).boundary_on desc;
end $$;
