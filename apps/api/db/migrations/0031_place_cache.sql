-- fleet: the geocoder's place cache (adapters' PlaceStore). Global, with no tenant column, because a provider's
-- name for a cell is the same for every tenant; reachable only through procedures, like alerts.settings. Keyed by
-- provider and cell, the cell computed by the caller (micro-degrees floor-divided by the size) and never by SQL, so
-- a grid change orphans old rows to expiry instead of making a key ambiguous. The point is kept for diagnosis
-- only. An empty name is a cached "the provider has no name here". A blocked row is staff's purge (F3): no name,
-- and no put replaces it until it expires. The name check is a floor under the adapters' clean_name (which
-- removes every control and format character); a phone number in a name is refused again when it reaches a
-- notification (alerts.phone_shaped).
create table fleet.place_cache(
    provider text not null check (provider ~ '^[a-z][a-z0-9_]{0,31}$'),
    cell_size integer not null check (cell_size between 1 and 1000000),
    cell_lat integer not null check (cell_lat between -90000000 and 90000000),
    cell_lon integer not null check (cell_lon between -180000000 and 180000000),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    name text not null check (char_length(name) <= 80
                              and name !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    kind text not null check (kind in ('stage', 'road', 'suburb', 'town', 'poi', 'area', 'unknown')),
    source text not null check (source ~ '^[a-z][a-z0-9_]{0,31}$'),
    blocked boolean not null default false,
    expires_at timestamptz not null,
    updated_at timestamptz not null default now(),
    primary key (provider, cell_size, cell_lat, cell_lon),
    check (not blocked or (name = '' and kind = 'unknown'))
);
create index place_cache_expires on fleet.place_cache(expires_at);
