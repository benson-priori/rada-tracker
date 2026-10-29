-- devices.expire_queued: queued -> expired for commands older than a cut-off.
-- Callers: rada_listener (about once a second).
-- Parameters: p_older_than.
-- Raises: nothing.
-- Invariants: cheap through the partial index commands_queued_by_created; returns the count expired.
create or replace function devices.expire_queued(p_older_than timestamptz)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_n integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    with u as (
        update devices.commands set status = 'expired'
         where status = 'queued' and created_at < p_older_than
        returning 1
    )
    select count(*) into v_n from u;
    return v_n;
end $$;
