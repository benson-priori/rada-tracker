-- fleet.json_number_between: whether a JSON value is a number in [p_lo, p_hi], and, with p_whole, a whole one.
-- Callers: procedures only, validating a JSON payload before anything is written.
-- Parameters: p_value (any JSON value, or null), p_lo, p_hi, p_whole.
-- Raises: nothing; anything that is not such a number is false, so a string, a boolean or a huge exponent never
-- reaches a cast that would raise.
create or replace function fleet.json_number_between(p_value jsonb, p_lo numeric, p_hi numeric,
                                                     p_whole boolean default false)
returns boolean
language sql immutable
set search_path = pg_catalog
as $$
    select case when jsonb_typeof(p_value) is distinct from 'number' then false
                when p_value::numeric not between p_lo and p_hi then false
                else not p_whole or p_value::numeric = trunc(p_value::numeric) end
$$;

-- fleet.distance_m: the great-circle distance in metres between two points, the haversine of fleet.zone_at.
-- Callers: procedures only.
create or replace function fleet.distance_m(p_lat1 double precision, p_lon1 double precision,
                                            p_lat2 double precision, p_lon2 double precision)
returns double precision
language sql immutable
set search_path = pg_catalog
as $$
    select 6371000 * 2 * asin(least(1, sqrt(
        sin(radians(p_lat2 - p_lat1) / 2) ^ 2
        + cos(radians(p_lat1)) * cos(radians(p_lat2)) * sin(radians(p_lon2 - p_lon1) / 2) ^ 2)))
$$;

-- fleet.json_text_between: whether a JSON value is a string of p_lo to p_hi characters once trimmed, holding no
-- control character.
-- Callers: procedures only, validating a JSON payload before anything is written.
create or replace function fleet.json_text_between(p_value jsonb, p_lo integer, p_hi integer)
returns boolean
language sql immutable
set search_path = pg_catalog
as $$
    select case when jsonb_typeof(p_value) is distinct from 'string' then false
                when (p_value #>> '{}') ~ '[[:cntrl:]]' then false
                else char_length(btrim(p_value #>> '{}')) between p_lo and p_hi end
$$;
