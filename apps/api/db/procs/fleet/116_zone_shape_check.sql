-- fleet.zone_shape_check: the one rule of what a zone is, for a zone of the draft and one published at once.
-- Callers: procedures only (fleet.zone_upsert, fleet.zone_publish_one).
-- Parameters: p_name, p_lat, p_lon, p_radius_m.
-- Returns the trimmed name.
-- Raises: RD400 zone_invalid.
create or replace function fleet.zone_shape_check(p_name text, p_lat double precision, p_lon double precision,
                                                  p_radius_m integer)
returns text
language plpgsql immutable
set search_path = pg_catalog, fleet
as $$
begin
    if p_name is null or length(btrim(p_name)) not between 1 and 60
       or p_lat is null or p_lat not between -90 and 90
       or p_lon is null or p_lon not between -180 and 180
       or p_radius_m is null or p_radius_m not between 20 and 20000 then
        raise exception 'a zone is a name, a point and a radius of 20..20000 m'
            using errcode = 'RD400', hint = 'zone_invalid';
    end if;
    return btrim(p_name);
end $$;
