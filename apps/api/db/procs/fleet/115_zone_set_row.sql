-- fleet.zone_set_row: project a zone set onto fleet.zone_set_t, with its zone count.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the zone set id.
-- Raises: nothing (a null composite when the set is not visible).
-- Invariants: read-only.
create or replace function fleet.zone_set_row(p_zone_set uuid)
returns fleet.zone_set_t
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select (s.id, s.tenant_id, s.version, s.status,
            (select count(*)::integer from fleet.zones z where z.zone_set_id = s.id),
            s.published_at, s.created_at)::fleet.zone_set_t
    from fleet.zone_sets s where s.id = p_zone_set
$$;
