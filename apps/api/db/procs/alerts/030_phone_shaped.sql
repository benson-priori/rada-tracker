-- alerts.phone_shaped: whether a text carries something written like a phone number: E.164 with a plus, or a Kenyan
-- mobile number in local (07.., 01..) or international (2547.., 2541..) form.
-- Internal: notifications never store a destination, so their params and an alert's title and body are refused if
-- they carry one.
-- Invariants: a digit run must stand alone. A letter, a digit or a hyphen next to it means it is part of something
-- else, so the hex groups of a uuid, an IMEI (15 digits) and a masked payer (2547****678) are not phone numbers.
create or replace function alerts.phone_shaped(p_text text) returns boolean
language sql immutable strict parallel safe
set search_path = pg_catalog
as $$
    select p_text ~ '(^|[^0-9A-Za-z-])(\+[1-9][0-9]{7,14}|0[17][0-9]{8}|254[17][0-9]{8})([^0-9A-Za-z-]|$)'
$$;
