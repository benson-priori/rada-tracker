-- trips.trip_reasons: check one trip object's close against its engine version and return its failing reasons.
-- Callers: procedures only (trips.engine_apply, trips.history_apply, trips.rerun_apply), so the three writers accept
-- the same closes. Not granted.
-- Parameters: p_engine_version (1 visit/confirm, 2 the state machine, 3 the state machine with noise runs, which
-- closes a trip for version 2's reasons and so takes version 2's rules), p_trip (the engine's trip object: status,
-- reason, and for versions 2 and 3 reasons, an array of strings).
-- Raises: RD400 trips_invalid (an unknown version, a closed trip without a reason its version knows, reasons that
-- are not distinct known strings, reasons on a version 1 or a Completed trip, a version 2 Completed trip that did not
-- arrive, a version 3 Completed trip that neither arrived nor returned to its origin (0092), or a version 2 or 3
-- Partial that does not say why).
-- Invariants: the same rules as the trips table's checks (migrations 0053, 0064 and 0092), raised here as trips_invalid
-- before the write so the worker gets a hint instead of a constraint name. A live trip has no reason and no reasons.
create or replace function trips.trip_reasons(p_engine_version integer, p_trip jsonb)
returns text[]
language plpgsql immutable
set search_path = pg_catalog
as $$
declare
    v_status text := p_trip ->> 'status';
    v_reason text := p_trip ->> 'reason';
    v_reasons text[];
    v_rules integer;
begin
    if p_engine_version is null or p_engine_version not in (1, 2, 3) then
        raise exception 'engine version % is not one the database knows', p_engine_version
            using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    v_rules := case when p_engine_version = 3 then 2 else p_engine_version end;
    if p_trip -> 'reasons' is not null and jsonb_typeof(p_trip -> 'reasons') <> 'array' then
        raise exception 'reasons is an array of strings' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    select coalesce(array_agg(e order by o), '{}') into v_reasons
    from jsonb_array_elements_text(coalesce(p_trip -> 'reasons', '[]'::jsonb)) with ordinality r(e, o);
    if v_status = 'live' then
        if v_reasons <> '{}' then
            raise exception 'a live trip has no reasons' using errcode = 'RD400', hint = 'trips_invalid';
        end if;
        return '{}';
    end if;
    if v_reason is null
       or (v_rules = 1 and v_reason <> all (array['arrived', 'short_turn', 'turned_back', 'long_stop', 'gap']))
       or (v_rules = 2
           and v_reason <> all (array['arrived', 'returned_to_origin', 'off_route_end', 'timeout', 'gap'])) then
        raise exception 'a closed trip needs a reason its engine version knows' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    if exists (select 1 from jsonb_array_elements(coalesce(p_trip -> 'reasons', '[]'::jsonb)) e
               where jsonb_typeof(e) <> 'string')
       or cardinality(v_reasons) <> (select count(distinct r) from unnest(v_reasons) r)
       or not v_reasons <@ array['low_checkpoints', 'missing_last_checkpoint', 'too_short', 'too_long',
                                 'km_out_of_range', 'returned_to_origin', 'off_route_end', 'timeout', 'gap'] then
        raise exception 'reasons are distinct known reasons' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    if v_reasons <> '{}' and (v_rules = 1 or v_status <> 'short') then
        raise exception 'only a version 2 or 3 Partial trip has reasons' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    if v_rules = 2 and v_status = 'done' and v_reason <> 'arrived'
       and not (p_engine_version = 3 and v_reason = 'returned_to_origin') then
        raise exception 'a Completed trip arrived' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    if v_rules = 2 and v_status = 'short'
       and ((v_reason = 'arrived' and v_reasons = '{}') or (v_reason <> 'arrived' and v_reason <> all (v_reasons))) then
        raise exception 'a Partial trip names why: its close, or a failed check on arrival'
            using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    return v_reasons;
end $$;
