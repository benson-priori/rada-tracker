-- tenancy.status_at: a tenant's status at an instant, from its status history (internal).
-- Callers: billing procedures and jobs, which judge a period by the status at its start however late they run.
-- Parameters: p_tenant, p_at.
-- Returns: active, suspended or closed; null before the tenant existed.
-- Invariants: not security definer: reads under the calling procedure's context. tenancy.tenant_set_status appends
-- every change, so the answer for a past instant never moves.
create or replace function tenancy.status_at(p_tenant uuid, p_at timestamptz)
returns text
language sql stable
set search_path = pg_catalog
as $$
    select l.status
    from tenancy.tenant_status_log l
    where l.tenant_id = p_tenant and l.from_at <= p_at
    order by l.from_at desc
    limit 1
$$;
