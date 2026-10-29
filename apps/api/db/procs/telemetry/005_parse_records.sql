-- telemetry.parse_records: typed rows from a jsonb array of AVL records, each flagged valid or not.
-- Callers: procedures only (telemetry.ingest_batch). Pure apart from reading the clock passed in.
-- Parameters: p_records (array of objects as rada/devices/codec.py emits them), p_now (the batch clock).
-- Raises: the cast errors of jsonb_to_recordset on malformed input; the caller maps them to RD400 records_invalid.
-- Invariants: valid means a time between 60 days ago and 5 minutes ahead and coordinates inside their ranges;
-- io is always an object.
create or replace function telemetry.parse_records(p_records jsonb, p_now timestamptz)
returns table("time" timestamptz, lat double precision, lon double precision, alt integer, angle integer,
              sats integer, speed integer, priority integer, event_io integer, io jsonb, valid boolean)
language sql stable
set search_path = pg_catalog
as $$
    select r.time, r.lat, r.lon, r.alt, r.angle, r.sats, r.speed, r.priority, r.event_io,
           case when jsonb_typeof(r.io) = 'object' then r.io else '{}'::jsonb end,
           coalesce(r.time <= p_now + interval '5 minutes' and r.time >= p_now - interval '60 days'
                    and r.lat between -90 and 90 and r.lon between -180 and 180, false)
    from jsonb_to_recordset(p_records)
         as r(time timestamptz, lat double precision, lon double precision, alt integer, angle integer,
              sats integer, speed integer, priority integer, event_io integer, io jsonb)
$$;
