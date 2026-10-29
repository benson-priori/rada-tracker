-- core.collection_shortcode_row: one listed shortcode as the API sees it.
-- Callers: procedures only (the collection_shortcode_* commands, to return what they wrote).
-- Parameters: p_shortcode.
-- Raises: nothing; null when the number is not listed.
-- Invariants: reads core.collection_shortcodes only, which has no tenant.
create or replace function core.collection_shortcode_row(p_shortcode text)
returns core.collection_shortcode_t
language sql stable
set search_path = pg_catalog
as $$
    select (c.shortcode, c.kind, c.label, c.advertised, c.added_by, c.added_at, c.retire_asked_by, c.retire_asked_at,
            c.retire_approved_by, c.retired_at, c.version, c.advertise_asked_by, c.advertise_asked_at,
            c.advertise_approved_by, c.advertised_at)::core.collection_shortcode_t
    from core.collection_shortcodes c where c.shortcode = p_shortcode;
$$;
