-- fleet.stale_after: how long a device may stay silent before the map calls its position stale. Twice the
-- model's stop period (Teltonika parameter 1000, seconds) and never under a minute, so the threshold follows the
-- configuration rather than a literal: a profile that reports every 300 s goes stale at 600 s, and reconfiguring
-- the fleet moves the map with it.
-- Callers: procedures only (fleet.latest_positions).
-- Parameters: p_model (devices.devices.model).
-- Raises: nothing.
-- Invariants: a model with no profile, or a profile whose parameter is not a plain number, falls back to the
-- 300 s default rather than failing a map read.
create or replace function fleet.stale_after(p_model text)
returns interval
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select make_interval(secs => greatest(2 * coalesce(
        (select (pr.params ->> '1000')::integer from devices.profiles pr
         where pr.model = p_model and pr.params ->> '1000' ~ '^[0-9]{1,6}$'), 300), 60))
$$;
