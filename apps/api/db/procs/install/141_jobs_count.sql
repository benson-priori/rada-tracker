-- install.jobs_count: how many jobs a filter reaches, so a screen can offer every page of the list.
-- Callers: rada_api.
-- Parameters: p_actor, p_filter: the filter of install.jobs_list; its limit and offset are checked and then ignored,
-- so one filter gives both the page and the total.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 filter_invalid.
-- Invariants: read-only. A technician counts only their own jobs, by the same install.jobs_scope the list uses.
create or replace function install.jobs_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_f jsonb;
begin
    v_f := install.jobs_scope(p_actor, p_filter);

    return (select count(*) from install.jobs_matching(v_f));
end $$;
