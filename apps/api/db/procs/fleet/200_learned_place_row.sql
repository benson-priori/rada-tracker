-- fleet.learned_place_row: project a learned place onto fleet.learned_place_t.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the place's row.
-- Raises: nothing.
-- Invariants: read-only. visits_7d counts the visit rows of the last seven days (learned_place_visits_by_place);
-- inside_zone is fleet.zone_at on the mean point, the newest published zone covering it, or null.
create or replace function fleet.learned_place_row(p fleet.learned_places)
returns fleet.learned_place_t
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select (p.id, p.tenant_id, p.kind, p.name, p.name_source, p.lat, p.lon, p.visits,
            (select count(*)::integer from fleet.learned_place_visits v
             where v.place_id = p.id and v.at > now() - interval '7 days'),
            p.first_seen, p.last_seen, p.status, p.zone_id,
            fleet.zone_at(p.tenant_id, p.lat, p.lon))::fleet.learned_place_t
$$;
