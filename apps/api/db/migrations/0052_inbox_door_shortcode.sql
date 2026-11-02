-- The shortcode in the path a Daraja body came in on. Each door's secret is per shortcode, so a body paid to
-- another shortcode means a leaked secret or a misregistered URL. Kept on the row so the verdict compares it
-- whoever judges the body, the webhook or the sweeper. Null for a row with no door: status results, SMS, manual,
-- and Daraja rows stored before the webhook passed one.
alter table payments.inbox add column door_shortcode text check (door_shortcode ~ '^[0-9]{5,7}$'),
    add constraint inbox_door_on_daraja
        check (door_shortcode is null or source in ('daraja_c2b', 'daraja_billing'));
