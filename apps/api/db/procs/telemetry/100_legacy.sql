-- The legacy history import: the old listener's records for one tracker, written as positions with source legacy.
-- Callers: rada_api (radactl, a super with legacy_import). Each starts with identity.assert_staff, so it raises
-- RD403 actor_unknown, actor_disabled, not_staff or permission_denied before anything else.
-- Invariants shared by all three: the seam is the first position Rada's own listener stored for the device, and no
-- legacy row is ever written at or after it, so the two sources never overlap and the live data stays as received.
-- An import writes no device_events, latest, last_seen or core event: it is history, not a report from the tracker,
-- so no alert, ignition edge or live card moves. The reads write no audit row; the import writes one per call.

-- telemetry.legacy_seam: the time of the first native position of a device, null while it has none.
-- Parameters: p_actor, p_imei.
-- Raises: RD400 imei_invalid.
create or replace function telemetry.legacy_seam(p_actor uuid, p_imei text)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_seam timestamptz;
begin
    perform identity.assert_staff(p_actor, 'legacy_import');
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    select min(p.time) into v_seam from telemetry.positions p where p.imei = p_imei and p.source = 'native';
    return v_seam;
end $$;

-- telemetry.legacy_import_batch: write at most 1000 legacy records of one device.
-- Parameters: p_actor, p_imei, p_records (the records shape of telemetry.ingest_batch, plus an optional received,
-- the old listener's receive time).
-- Raises: RD400 imei_invalid, records_invalid, batch_too_large; RD404 device_unknown.
-- Invariants: the rows parse exactly as ingest_batch parses them (telemetry.parse_records), so the 60-day window
-- holds here too; a row outside it, or at or after the seam, is counted as rejected. One position per
-- (imei, time, lat, lon, io_hash), so a rerun inserts nothing and counts duplicates. received_at is the record's
-- received, else its time, and never later than now. The tenant is the device's, as ingest_batch stamps it. Never
-- quarantined: the flag judges what a tracker reports to Rada, and these rows predate Rada.
-- Returns the inserted, duplicate and rejected counts.
create or replace function telemetry.legacy_import_batch(p_actor uuid, p_imei text, p_records jsonb,
    out inserted integer, out duplicates integer, out rejected integer)
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_dev devices.devices%rowtype;
    v_now timestamptz := now();
    v_seam timestamptz;
    v_total integer;
    v_valid integer;
    v_min timestamptz;
    v_max timestamptz;
begin
    v_seam := telemetry.legacy_seam(p_actor, p_imei);
    perform set_config('app.bypass_rls', 'on', true);
    select * into v_dev from devices.devices d where d.imei = p_imei;
    if not found then
        raise exception 'device % is not in inventory', p_imei using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if p_records is null or jsonb_typeof(p_records) <> 'array' then
        raise exception 'records must be a json array' using errcode = 'RD400', hint = 'records_invalid';
    end if;
    v_total := jsonb_array_length(p_records);
    if v_total > 1000 then
        raise exception 'at most 1000 records per batch' using errcode = 'RD400', hint = 'batch_too_large';
    end if;
    begin
        with parsed as (
            select r.time, r.lat, r.lon, r.alt, r.angle, r.sats, r.speed, r.priority, r.event_io, r.io,
                   r.valid and (v_seam is null or r.time < v_seam) as kept,
                   case when jsonb_typeof(e.rec -> 'received') = 'string'
                        then (e.rec ->> 'received')::timestamptz end as received
            from jsonb_array_elements(p_records) e(rec)
            cross join lateral telemetry.parse_records(jsonb_build_array(e.rec), v_now) r
        ), valid as (
            select * from parsed x where x.kept
        ), ins as (
            insert into telemetry.positions as p (imei, time, received_at, tenant_id, lat, lon, alt, angle, sats,
                                                  speed, priority, event_io, io, io_hash, quarantined, source)
            select p_imei, v.time, least(coalesce(v.received, v.time), v_now), v_dev.tenant_id, v.lat, v.lon, v.alt,
                   v.angle, v.sats, v.speed, v.priority, v.event_io, v.io, md5(v.io::text)::uuid, false, 'legacy'
            from valid v
            on conflict (imei, time, lat, lon, io_hash) do nothing
            returning p.time
        )
        select (select count(*) from valid), (select count(*) from ins),
               (select min(i.time) from ins i), (select max(i.time) from ins i)
          into v_valid, inserted, v_min, v_max;
    exception when invalid_datetime_format or invalid_text_representation or numeric_value_out_of_range
                or datetime_field_overflow or invalid_parameter_value then
        raise exception 'records are malformed' using errcode = 'RD400', hint = 'records_invalid';
    end;
    rejected := v_total - v_valid;
    duplicates := v_valid - inserted;
    perform audit.record(p_actor, v_dev.tenant_id, 'telemetry.legacy_imported',
                         jsonb_build_object('imei', p_imei, 'records', v_total, 'inserted', inserted,
                                            'duplicates', duplicates, 'rejected', rejected,
                                            'first', v_min, 'last', v_max));
end $$;

-- telemetry.legacy_day_counts: legacy and native positions of one device per UTC day, for the import's report.
-- Callers: rada_api (radactl legacy report, through rada.ops.legacy_pg), which unions these days with the days the
-- archive files hold, to name both the days a file has rows for and Rada does not and the days Rada holds legacy
-- rows for and the files do not. That second half is why the read is not bounded to a date range: a range given by
-- the caller can only be the span of the files it is auditing, and inside that span the audit cannot see the rows
-- it exists to find. It is bounded instead by reading no heap at all.
-- Parameters: p_actor, p_imei.
-- Raises: RD400 imei_invalid.
-- Invariants: every UTC day the device has a fix for appears exactly once, oldest first; legacy + native is the
-- day's whole count, so native is taken as the difference rather than counted. The day's total comes from
-- positions_dedupe and its legacy share from positions_legacy_first, both of which lead with (imei, time): source
-- is in neither index, and counting it directly meant a heap fetch per fix and a sort of every fix of the device's
-- history, which was 100,956 blocks, 2,740 of them temp, and 1.8 s at 265,000 fixes, growing with every import.
create or replace function telemetry.legacy_day_counts(p_actor uuid, p_imei text)
returns table(day date, legacy integer, native integer)
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
begin
    perform telemetry.legacy_seam(p_actor, p_imei);
    perform set_config('app.bypass_rls', 'on', true);
    return query
        with total as (
            select (p.time at time zone 'UTC')::date as day, count(*)::integer as fixes
            from telemetry.positions p
            where p.imei = p_imei
            group by 1
        ), legacy as (
            select (p.time at time zone 'UTC')::date as day, count(*)::integer as fixes
            from telemetry.positions p
            where p.imei = p_imei and p.source = 'legacy'
            group by 1
        )
        select t.day, coalesce(l.fixes, 0), t.fixes - coalesce(l.fixes, 0)
        from total t
        left join legacy l on l.day = t.day
        order by t.day;
end $$;
