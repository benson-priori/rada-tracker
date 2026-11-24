-- trips.thresholds_active: the state machine's thresholds in force, the newest version.
-- Callers: rada_worker (the trip engine, version 2).
-- Returns: the whole trips.engine_thresholds row, so a new threshold is a migration and nothing else here.
create or replace function trips.thresholds_active()
returns trips.engine_thresholds
language sql stable
security definer set search_path = pg_catalog
as $$
    select t.* from trips.engine_thresholds t order by t.version desc limit 1
$$;

-- trips.thresholds_set: a staff super sets some thresholds; the rest keep their values.
-- Callers: rada_api (staff with engine_thresholds).
-- Parameters: p_actor; p_expected_version, the version the change was made against; p_changes, an object of column
-- name to JSON number (null only for max_hdop, which turns the HDOP check off; norm_band_hours takes a JSON array of
-- 1 to 8 strictly ascending start hours 0..23); p_note, why (1..500 characters).
-- Returns: the version now in force, and whether this call wrote it.
-- Raises: RD403 from identity.assert_staff; RD409 thresholds_stale; RD400 thresholds_invalid.
-- Invariants:
--  1. A change is a new version; no version is edited. The lock serialises setters, so the version check holds.
--  2. The keys allowed are the table's own threshold columns, read from the catalogue, so a new column needs no
--     change here.
--  3. A change that sets every value to what it already is writes nothing and returns the active version.
--  4. Audited with the old and the new value of each changed threshold.
--  5. A new version queues the last 28 operating days of every fitted vehicle for the re-run
--     (trips.rerun_enqueue_days), so the worker rebuilds them under it; the count goes in the audit row.
create or replace function trips.thresholds_set(p_actor uuid, p_expected_version integer, p_changes jsonb,
                                               p_note text default null)
returns table(version integer, changed boolean)
language plpgsql volatile
security definer set search_path = pg_catalog
as $$
declare
    v_active trips.engine_thresholds;
    v_new trips.engine_thresholds;
    v_keys text[];
    v_diff jsonb;
    v_requeued integer;
begin
    perform identity.assert_staff(p_actor, 'engine_thresholds');
    lock table trips.engine_thresholds in share row exclusive mode;
    v_active := trips.thresholds_active();
    if p_expected_version is distinct from v_active.version then
        raise exception 'the thresholds are at version %, not %; reload them and set again',
                        v_active.version, p_expected_version
            using errcode = 'RD409', hint = 'thresholds_stale';
    end if;

    select array_agg(a.attname::text) into v_keys
    from pg_attribute a
    where a.attrelid = 'trips.engine_thresholds'::regclass and a.attnum > 0 and not a.attisdropped
      and a.attname not in ('version', 'note', 'created_by', 'created_at');
    if jsonb_typeof(p_changes) is distinct from 'object'
       or exists (select 1 from jsonb_each(p_changes) c
                  where c.key <> all (v_keys)
                     or not case
                         when c.key = 'norm_band_hours' then
                             case when jsonb_typeof(c.value) = 'array'
                                  then not exists (select 1 from jsonb_array_elements(c.value) e(v)
                                                   where jsonb_typeof(e.v) <> 'number')
                                  else false end
                         when c.key = 'max_hdop' then jsonb_typeof(c.value) in ('number', 'null')
                         else jsonb_typeof(c.value) = 'number' end) then
        raise exception 'changes is an object of threshold name to number (max_hdop may be null, norm_band_hours is an array of hours)'
            using errcode = 'RD400', hint = 'thresholds_invalid';
    end if;
    if p_note is not null and char_length(p_note) not between 1 and 500 then
        raise exception 'a note is 1 to 500 characters' using errcode = 'RD400', hint = 'thresholds_invalid';
    end if;

    begin
        v_new := jsonb_populate_record(v_active, p_changes);
    exception when invalid_text_representation or numeric_value_out_of_range then
        raise exception 'a whole-number threshold was given a fraction, or a number out of range'
            using errcode = 'RD400', hint = 'thresholds_invalid';
    end;
    select jsonb_object_agg(n.key, jsonb_build_array(o.value, n.value)) into v_diff
    from jsonb_each(to_jsonb(v_new)) n
    join jsonb_each(to_jsonb(v_active)) o on o.key = n.key
    where n.key = any (v_keys) and n.value is distinct from o.value;
    if v_diff is null then
        return query select v_active.version, false;
        return;
    end if;

    v_new.version := v_active.version + 1;
    v_new.note := p_note;
    v_new.created_by := p_actor;
    v_new.created_at := now();
    begin
        insert into trips.engine_thresholds select (v_new).*;
    exception when check_violation then
        raise exception 'a threshold is outside its range, timeout_factor is below duration_high_factor, or the band hours are not 1 to 8 ascending hours'
            using errcode = 'RD400', hint = 'thresholds_invalid';
    end;
    v_requeued := trips.rerun_enqueue_days(28);
    perform audit.record(p_actor, null, 'trips.thresholds_set', jsonb_build_object(
        'from', v_active.version, 'to', v_new.version, 'changes', v_diff, 'note', p_note, 'requeued', v_requeued));
    return query select v_new.version, true;
end $$;

-- trips.thresholds_list: every version of the thresholds, newest first, for the staff screen and its history.
-- Callers: rada_api (staff with engine_thresholds).
-- Parameters: p_actor; p_before, the keyset (versions below it; null from the newest); p_limit 1..200.
-- Raises: RD403 from identity.assert_staff; RD400 limit_invalid.
create or replace function trips.thresholds_list(p_actor uuid, p_before integer default null,
                                                p_limit integer default 50)
returns setof trips.engine_thresholds
language plpgsql stable
security definer set search_path = pg_catalog
as $$
begin
    perform identity.assert_staff(p_actor, 'engine_thresholds');
    if p_limit is null or p_limit not between 1 and 200 then
        raise exception 'limit is 1..200' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
    select t.* from trips.engine_thresholds t
    where p_before is null or t.version < p_before
    order by t.version desc
    limit p_limit;
end $$;
