-- fleet.zone_at: the name of the published zone a point sits in, or null. Nearest centre first; zones that share a
-- centre (a stage drawn inside a town at the same pin) give the point to the smaller radius, then to the name in
-- code-point order, the engine's ZoneSet.locate rule (ADR-0031), so the map and the trips never disagree. The
-- distance is a haversine computed inline: the geometry is circles of tens to thousands of metres, so PostGIS or
-- earthdistance would buy accuracy nobody can see, at the cost of an extension on a managed cluster.
-- Callers: procedures only (fleet.latest_positions, later the trip engine).
-- Parameters: p_tenant, p_lat, p_lon.
-- Raises: nothing.
-- Invariants: reads the newest published set; a bounding box on latitude and longitude cuts the candidates
-- before the trigonometry, so a fleet-wide map read stays one index scan per vehicle. The longitude half-width
-- scales with the cosine of the circle's furthest latitude, so the box never cuts a point the haversine accepts.
create or replace function fleet.zone_at(p_tenant uuid, p_lat double precision, p_lon double precision)
returns text
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select z.name
    from fleet.zones z
    where p_lat is not null and p_lon is not null
      and z.zone_set_id = (select s.id from fleet.zone_sets s
                           where s.tenant_id = p_tenant and s.status = 'published'
                           order by s.version desc limit 1)
      and z.lat between p_lat - (z.radius_m / 111000.0) - 0.0001 and p_lat + (z.radius_m / 111000.0) + 0.0001
      and abs(z.lon - p_lon) <= z.radius_m / 111000.0 / greatest(cos(radians(abs(p_lat) + z.radius_m / 111000.0)), 0.01)
                                + 0.0001
      and 6371000 * 2 * asin(sqrt(
            sin(radians(z.lat - p_lat) / 2) ^ 2
            + cos(radians(p_lat)) * cos(radians(z.lat)) * sin(radians(z.lon - p_lon) / 2) ^ 2)) <= z.radius_m
    order by sin(radians(z.lat - p_lat) / 2) ^ 2
             + cos(radians(p_lat)) * cos(radians(z.lat)) * sin(radians(z.lon - p_lon) / 2) ^ 2,
             z.radius_m, z.name collate "C"
    limit 1
$$;
