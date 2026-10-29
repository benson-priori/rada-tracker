-- devices.mask_secrets: hide the values of a tracker's access parameters in command text and tracker answers:
-- 3003 SMS login, 3004 SMS password, 802 Bluetooth PIN, as in "setparam 3003:x;3004:y" and "Param ID:3004 Value:y".
-- Callers: procedures only (devices.to_command_t). Pure.
-- Parameters: p_text (null stays null).
-- Raises: nothing.
-- Invariants: every value of those three parameters reads as ***; other parameters and longer numbers ending in the
-- same digits (13003) are left alone. The stored text stays clear, because the listener sends it as written.
create or replace function devices.mask_secrets(p_text text)
returns text
language sql immutable strict parallel safe
set search_path = pg_catalog
as $$
    select regexp_replace(p_text, '(?<![0-9])(3003|3004|802)(:|[[:space:]]+Value:)[^;[:space:]]+', '\1\2***', 'g')
$$;
