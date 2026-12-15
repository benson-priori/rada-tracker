-- fleet.zone_row: project a zone onto fleet.zone_t.
-- Callers: procedures only.
-- Parameters: p_z.
-- Raises: nothing.
create or replace function fleet.zone_row(p_z fleet.zones)
returns fleet.zone_t
language sql immutable
set search_path = pg_catalog, fleet
as $$
    select (p_z.id, p_z.zone_set_id, p_z.name, p_z.lat, p_z.lon, p_z.radius_m, p_z.main, p_z.aliases)::fleet.zone_t
$$;

-- fleet.zone_names_free: refuse names another place already goes by.
-- Callers: procedures only (fleet.zone_publish_one, fleet.zone_names_set), under the tenant's zone set lock and with
-- the tenant's rows readable. Security invoker, so no role reaches the table through it.
-- Parameters: p_sets (the sets to look in; null entries are ignored), p_names, p_besides (zones that do not count).
-- Raises: RD409 zone_name_taken, its message naming the place.
-- Invariants: a zone goes by its name and its other names, compared trimmed and in any case.
create or replace function fleet.zone_names_free(p_sets uuid[], p_names text[], p_besides uuid[])
returns void
language plpgsql stable
security invoker set search_path = pg_catalog, fleet
as $$
declare
    v_holder text;
begin
    select z.name into v_holder
    from fleet.zones z
    where z.zone_set_id = any(p_sets) and not z.id = any(p_besides)
      and exists (select 1 from unnest(p_names) n, unnest(z.name || z.aliases) held
                  where lower(btrim(n)) = lower(btrim(held)))
    order by z.name collate "C"
    limit 1;
    if found then
        raise exception 'the place called "%" already goes by that name', v_holder
            using errcode = 'RD409', hint = 'zone_name_taken';
    end if;
end $$;
