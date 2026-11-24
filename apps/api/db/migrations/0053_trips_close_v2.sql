-- Engine version 2 (the state machine) closes a trip for other reasons than version 1, and a Partial trip says every
-- reason it failed, not one. close_reason keeps the transition that ended the trip; reasons holds each failing reason.
-- Each version's closes are checked against that version's list, so a version 1 trip can never carry a version 2
-- reason or the reverse; stale is the stale job's close and fits either. Rows written before this have version 1 and
-- no reasons, so they all pass. A Completed (done) trip has no reasons, and under version 2 it arrived; a Partial
-- (short) version 2 trip names why: its transition when it did not arrive, at least one validation reason when it did.
alter table trips.trips drop constraint trips_close_reason_check;
alter table trips.trips add column reasons text[] not null default '{}';
alter table trips.trips
    add constraint trips_close_reason_known check (
        close_reason is null or close_reason = 'stale'
        or (engine_version = 1 and close_reason in ('arrived', 'short_turn', 'turned_back', 'long_stop', 'gap'))
        or (engine_version = 2 and close_reason in ('arrived', 'returned_to_origin', 'off_route_end', 'timeout', 'gap'))),
    add constraint trips_reasons_known check (
        reasons <@ array['low_checkpoints', 'missing_last_checkpoint', 'too_short', 'too_long', 'km_out_of_range',
                         'returned_to_origin', 'off_route_end', 'timeout', 'gap']
        and (engine_version = 2 or reasons = '{}') and (status = 'short' or reasons = '{}')),
    add constraint trips_v2_status_says_why check (
        engine_version <> 2 or status = 'live' or close_reason = 'stale'
        or (status = 'done' and close_reason = 'arrived')
        or (status = 'short'
            and case when close_reason = 'arrived' then reasons <> '{}' else close_reason = any (reasons) end));
