-- billing.statement_pulled: mark a paybill's statement as stored whole up to the end of a range (section 5.2).
-- Callers: rada_worker, once every page of a billing.pull_window range has been stored by billing.statement_record,
-- with that range's end_at. Never after a failed or partial pull: the next range starts from this mark.
-- Parameters: p_shortcode (a listed paybill); p_through (the range's end; never later than now()).
-- Raises: RD400 as_of_invalid; RD404 shortcode_not_found (not a listed paybill).
-- Invariants: the mark only moves forward, to the later of the old and new instants, so two overlapping runs, or one
-- that finishes late with an earlier end, never move it back.
-- Returns the mark now in force.
create or replace function billing.statement_pulled(p_shortcode text, p_through timestamptz)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_through timestamptz;
begin
    if p_through is null or p_through > now() then
        raise exception 'the instant is later than now' using errcode = 'RD400', hint = 'as_of_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if not exists (select 1 from core.collection_shortcodes c
                   where c.shortcode = p_shortcode and c.kind = 'paybill') then
        raise exception 'no such paybill' using errcode = 'RD404', hint = 'shortcode_not_found';
    end if;
    insert into billing.statement_pulls as m (shortcode, through_at) values (p_shortcode, p_through)
    on conflict (shortcode) do update set through_at = greatest(m.through_at, excluded.through_at)
    returning m.through_at into v_through;
    return v_through;
end $$;
