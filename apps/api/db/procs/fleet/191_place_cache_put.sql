-- fleet.place_cache_put: cache a provider's name for a cell, for the geocoder.
-- Callers: rada_api, rada_worker (adapters' PgPlaceStore).
-- Parameters: p_provider and p_source (^[a-z][a-z0-9_]{0,31}$), p_cell_size (1..1000000 micro-degrees),
-- p_cell_lat and p_cell_lon (the caller's cell), p_lat and p_lon (the geocoded point, for diagnosis), p_name (at
-- most 80 characters, no control or format character, '' for no name), p_kind (stage, road, suburb, town, poi,
-- area, unknown), p_ttl_seconds (1..31536000).
-- Raises: RD400 place_invalid.
-- Invariants: an upsert on (provider, size, cell); the last write wins, since two workers racing one cell write
-- the same answer, except over a block that has not expired: staff blocked that name (fleet.place_cache_purge),
-- and a worker that asked the provider just before the purge must not put it back. The cell is never recomputed
-- here (the caller's rule is the one rule).
create or replace function fleet.place_cache_put(p_provider text, p_cell_size integer, p_cell_lat integer,
                                                 p_cell_lon integer, p_lat double precision, p_lon double precision,
                                                 p_name text, p_kind text, p_source text, p_ttl_seconds integer)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
begin
    if p_provider is null or p_provider !~ '^[a-z][a-z0-9_]{0,31}$'
       or p_source is null or p_source !~ '^[a-z][a-z0-9_]{0,31}$'
       or p_cell_size is null or p_cell_size not between 1 and 1000000
       or p_cell_lat is null or p_cell_lat not between -90000000 and 90000000
       or p_cell_lon is null or p_cell_lon not between -180000000 and 180000000
       or p_lat is null or p_lat not between -90 and 90
       or p_lon is null or p_lon not between -180 and 180
       or p_name is null or char_length(p_name) > 80
       or p_name ~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'
       or p_kind is null or p_kind not in ('stage', 'road', 'suburb', 'town', 'poi', 'area', 'fuel', 'car_wash', 'garage', 'unknown')
       or p_ttl_seconds is null or p_ttl_seconds not between 1 and 31536000 then
        raise exception 'a place is a provider, a cell, a point on the earth, a name of at most 80 printable '
                        'characters, a known kind and a ttl of 1..31536000 seconds'
            using errcode = 'RD400', hint = 'place_invalid';
    end if;
    insert into fleet.place_cache as c(provider, cell_size, cell_lat, cell_lon, lat, lon, name, kind, source,
                                       expires_at)
    values (p_provider, p_cell_size, p_cell_lat, p_cell_lon, p_lat, p_lon, p_name, p_kind, p_source,
            now() + make_interval(secs => p_ttl_seconds))
    on conflict (provider, cell_size, cell_lat, cell_lon) do update
        set lat = excluded.lat, lon = excluded.lon, name = excluded.name, kind = excluded.kind,
            source = excluded.source, blocked = false, expires_at = excluded.expires_at, updated_at = now()
        where not (c.blocked and c.expires_at > now());
end $$;
