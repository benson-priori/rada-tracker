-- fleet.learned_place_name: the one name rule of a learned place, for the geocoder's name and an owner's.
-- Callers: procedures only (learned_place_observe, learned_place_rename).
-- Parameters: p_name (as given; null or blank is no name).
-- Raises: RD400 name_invalid.
-- Invariants: returns the trimmed name, or null for none. Refuses over 80 characters, a control, line-break or
-- bidi character (the table's floor, so a bad name is a typed error and never a check violation), and a phone
-- number (alerts.phone_shaped, the rule of alert text), because a place name reaches screens and notices.
create or replace function fleet.learned_place_name(p_name text)
returns text
language plpgsql immutable
set search_path = pg_catalog, fleet
as $$
declare
    v_name text := nullif(btrim(p_name), '');
begin
    if v_name is not null
       and (char_length(v_name) > 80
            or v_name ~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'
            or alerts.phone_shaped(v_name)) then
        raise exception 'a place name is up to 80 characters of plain text with no phone number'
            using errcode = 'RD400', hint = 'name_invalid';
    end if;
    return v_name;
end $$;
