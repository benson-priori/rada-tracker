-- fleet.place_cache_get: the cached name of a provider's cell, for the geocoder.
-- Callers: rada_api, rada_worker (adapters' PgPlaceStore).
-- Parameters: p_provider (the geocoder's name), p_cell_size, p_cell_lat, p_cell_lon (the caller's cell).
-- Raises: nothing.
-- Invariants: zero rows on a miss or an expired row; an expired row is never served, whether or not the prune has
-- run. An empty name is a cached "no name here", and a blocked cell reads the same way, so the caller shows
-- coordinates and does not ask the provider again. A read never refuses: a malformed key is a miss.
create or replace function fleet.place_cache_get(p_provider text, p_cell_size integer, p_cell_lat integer,
                                                 p_cell_lon integer)
returns table(name text, kind text, source text)
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select c.name, c.kind, c.source
    from fleet.place_cache c
    where c.provider = p_provider and c.cell_size = p_cell_size and c.cell_lat = p_cell_lat
      and c.cell_lon = p_cell_lon and c.expires_at > now()
$$;
