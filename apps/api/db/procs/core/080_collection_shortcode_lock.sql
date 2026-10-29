-- core.collection_shortcode_lock: the one lock under which a number becomes Rada's or a vehicle's.
-- Callers: procedures only (core.collection_shortcode_add, fleet.vehicle_set_payment_target).
-- Parameters: p_shortcode (the digits as stored on either side).
-- Raises: nothing.
-- Invariants: a transaction advisory lock keyed on the digits, so listing a shortcode and pointing a vehicle at it
-- serialise, and each sees the other's committed row before it checks. Without it both checks pass at once and the
-- number ends up on both sides.
create or replace function core.collection_shortcode_lock(p_shortcode text)
returns void
language sql volatile
set search_path = pg_catalog
as $$
    select pg_advisory_xact_lock(hashtextextended('core.collection_shortcode:' || p_shortcode, 0));
$$;
