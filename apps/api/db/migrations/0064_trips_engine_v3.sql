-- Engine version 3 is version 2 plus noise runs (holding loops and service visits become excursions) and closes a trip
-- for version 2's reasons, so a version 3 trip takes version 2's checks. The checks from 0053 named version 2 alone,
-- so no version 3 trip with a close could be stored. trips_v2_status_says_why becomes trips_status_says_why, since it
-- now holds for both. Every row stored so far is version 1 or 2, so they all pass as before.
-- trips.engine_states.behind_alerted_at is when trips.job_engine_behind told staff that the vehicle's engine had fallen
-- behind its positions; it is cleared once the engine has caught up, so each stall raises one alert.
alter table trips.trips
    drop constraint trips_close_reason_known,
    drop constraint trips_reasons_known,
    drop constraint trips_v2_status_says_why;
alter table trips.trips
    add constraint trips_close_reason_known check (
        close_reason is null or close_reason = 'stale'
        or (engine_version = 1 and close_reason in ('arrived', 'short_turn', 'turned_back', 'long_stop', 'gap'))
        or (engine_version in (2, 3)
            and close_reason in ('arrived', 'returned_to_origin', 'off_route_end', 'timeout', 'gap'))),
    add constraint trips_reasons_known check (
        reasons <@ array['low_checkpoints', 'missing_last_checkpoint', 'too_short', 'too_long', 'km_out_of_range',
                         'returned_to_origin', 'off_route_end', 'timeout', 'gap']
        and (engine_version in (2, 3) or reasons = '{}') and (status = 'short' or reasons = '{}')),
    add constraint trips_status_says_why check (
        engine_version not in (2, 3) or status = 'live' or close_reason = 'stale'
        or (status = 'done' and close_reason = 'arrived')
        or (status = 'short'
            and case when close_reason = 'arrived' then reasons <> '{}' else close_reason = any (reasons) end));

alter table trips.engine_states add column behind_alerted_at timestamptz;
