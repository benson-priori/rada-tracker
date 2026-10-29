-- devices.luhn_ok: Luhn check for a 15-digit IMEI (same algorithm as the old store.luhn_ok).
-- Callers: procedures only (devices.add_to_stock). Pure.
-- Parameters: p_imei.
-- Raises: nothing; false for anything that is not 15 digits with a valid check digit.
-- Invariants: a mistyped IMEI never enters inventory.
create or replace function devices.luhn_ok(p_imei text)
returns boolean
language sql immutable strict parallel safe
set search_path = pg_catalog
as $$
    select p_imei ~ '^[0-9]{15}$'
       and (select sum(case when ord % 2 = 1 then d
                            when d * 2 > 9 then d * 2 - 9
                            else d * 2 end) % 10 = 0
            from unnest(string_to_array(reverse(p_imei), null)) with ordinality as t(ch, ord)
            cross join lateral (select ch::integer as d) as c)
$$;
