-- fleet.plate_norm, fleet.plate_ok: one spelling of a number plate everywhere. Upper case, single spaces,
-- trimmed; a plate is 2 to 16 characters of letters, digits, spaces or dashes and starts with a letter or digit.
-- Callers: procedures only (and devices.add_to_stock's own check, which predates this and agrees with it).
-- Parameters: the plate as the user typed it.
-- Raises: nothing.
-- Invariants: pure. Normalising before comparing is what makes a member's vehicle_scope match a device's plate.
create or replace function fleet.plate_norm(p_plate text)
returns text
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select nullif(regexp_replace(btrim(upper(p_plate)), '\s+', ' ', 'g'), '')
$$;

create or replace function fleet.plate_ok(p_plate text)
returns boolean
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select fleet.plate_norm(p_plate) ~ '^[A-Z0-9][A-Z0-9 -]{1,15}$'
$$;
