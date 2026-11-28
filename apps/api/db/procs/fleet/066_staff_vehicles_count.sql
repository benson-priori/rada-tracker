-- fleet.staff_vehicles_count: how many vehicles the office's filter reaches across every fleet, so the screen can
-- offer every page of the list.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with vehicle_reassign), p_filter: the filter of fleet.staff_vehicles_list; its limit
-- and offset are checked and then ignored, so one filter gives both the page and the total.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: read-only, and counts over every fleet like the list it belongs to, so the same permission gates it.
-- It counts through fleet.staff_vehicles_matching, so the total can never describe a different set from the page.
create or replace function fleet.staff_vehicles_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'vehicle_reassign');
    perform fleet.staff_vehicle_filter_check(v_f);

    return (select count(*) from fleet.staff_vehicles_matching(v_f));
end $$;
