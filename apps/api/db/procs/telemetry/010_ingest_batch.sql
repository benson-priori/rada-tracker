-- telemetry.ingest_batch: persist one AVL packet from an accepted tracker, in one transaction.
-- Callers: rada_listener.
-- Parameters: p_imei (15 digits), p_peer (ip:port), p_raw (AVL body, at most 70000 bytes), p_records (jsonb
-- array of records, shape in db/CONTRACT.md).
-- Raises: RD400 imei_invalid; RD404 device_unknown; RD409 device_retired; RD400 packet_too_large,
-- records_invalid, batch_too_large.
-- Invariants: the raw packet is stored before any derivation (it is the append-only record, so no audit row);
-- one position per (imei, time, lat, lon, io_hash) so a resent packet inserts nothing; ignition edges are derived
-- only from rows inserted in this call, in time order, starting from latest.ignition, exactly as the old
-- store.save_records; latest never moves backwards; a quarantined device stores rows flagged quarantined and
-- emits no event; implausible times are counted as rejected, never raised, so a tracker with a broken clock
-- still gets its ACK. An unquarantined row inserted at or before the engine cursor of the vehicle linked at that time
-- is one the live engine never reads (it reads after its cursor), so its operating day goes on trips.rerun_queue,
-- keeping the earliest late time, bumping the row's revision and making a back-fill's day-bounded row run to now.
-- The cursor is never past latest.time, so a batch
-- wholly after latest skips that lookup and the in-order path costs nothing more.
-- Flow: validate -> raw_packets -> one statement inserting positions and ignition edges from the inserted rows
-- -> clock_backwards flag -> rerun queue -> latest upsert -> devices.last_seen -> telemetry.received event.
create or replace function telemetry.ingest_batch(p_imei text, p_peer text, p_raw bytea, p_records jsonb,
    out inserted integer, out duplicates integer, out rejected integer, out quarantined boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_dev devices.devices%rowtype;
    v_latest telemetry.latest%rowtype;
    v_now timestamptz := now();
    v_total integer;
    v_valid integer;
    v_min timestamptz;
    v_max timestamptz;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    select * into v_dev from devices.devices where imei = p_imei;
    if not found then
        raise exception 'device % is not in inventory', p_imei using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_dev.status = 'retired' then
        raise exception 'device % is retired', p_imei using errcode = 'RD409', hint = 'device_retired';
    end if;
    if length(coalesce(p_raw, ''::bytea)) > 70000 then
        raise exception 'packet larger than 70000 bytes' using errcode = 'RD400', hint = 'packet_too_large';
    end if;
    if p_records is null or jsonb_typeof(p_records) <> 'array' then
        raise exception 'records must be a json array' using errcode = 'RD400', hint = 'records_invalid';
    end if;
    v_total := jsonb_array_length(p_records);
    if v_total > 1000 then
        raise exception 'at most 1000 records per batch' using errcode = 'RD400', hint = 'batch_too_large';
    end if;
    insert into telemetry.raw_packets(imei, peer, body, records)
    values (p_imei, left(p_peer, 64), coalesce(p_raw, ''::bytea), v_total);
    inserted := 0;
    duplicates := 0;
    rejected := 0;
    quarantined := v_dev.quarantined;
    if v_total = 0 then
        return;
    end if;
    select * into v_latest from telemetry.latest where imei = p_imei;
    begin
        with valid as (
            select r.* from telemetry.parse_records(p_records, v_now) r where r.valid
        ), ins as (
            insert into telemetry.positions as p (imei, time, tenant_id, lat, lon, alt, angle, sats, speed, priority,
                                                  event_io, io, io_hash, quarantined)
            select p_imei, v.time, v_dev.tenant_id, v.lat, v.lon, v.alt, v.angle, v.sats, v.speed, v.priority,
                   v.event_io, v.io, md5(v.io::text)::uuid, v_dev.quarantined
            from valid v
            on conflict (imei, time, lat, lon, io_hash) do nothing
            returning p.time, p.io
        ), edges as (
            select i.time, (i.io->>'239')::integer as v,
                   lag((i.io->>'239')::integer) over (order by i.time) as prev
            from ins i
            where i.io->>'239' ~ '^[0-9]{1,9}$'
        ), ev as (
            insert into telemetry.device_events(imei, tenant_id, time, kind, value)
            select p_imei, v_dev.tenant_id, e.time, 'ignition', e.v
            from edges e
            where e.v is distinct from coalesce(e.prev, v_latest.ignition)
            on conflict (imei, time, kind) do nothing
            returning 1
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
    if v_valid = 0 then
        return;
    end if;
    if inserted > 0 and v_latest.time is not null and v_min < v_latest.time then
        insert into telemetry.device_events(imei, tenant_id, time, kind, value)
        values (p_imei, v_dev.tenant_id, v_min, 'clock_backwards',
                floor(extract(epoch from v_latest.time - v_min))::bigint)
        on conflict (imei, time, kind) do nothing;
    end if;
    if inserted > 0 and not v_dev.quarantined and v_latest.time is not null and v_min <= v_latest.time then
        insert into trips.rerun_queue as q (vehicle_id, day, late_from)
        select d.vehicle_id, core.operating_day(v_min), v_min
        from fleet.vehicle_devices d
        join trips.engine_states s on s.vehicle_id = d.vehicle_id
        where d.imei = p_imei and d.effective_from <= v_min and (d.effective_to is null or d.effective_to > v_min)
          and s.cursor_time >= v_min
        on conflict (vehicle_id, day) do update
            set late_from = least(q.late_from, excluded.late_from), revision = q.revision + 1, touched_at = now(),
                day_bounded = false;
    end if;
    insert into telemetry.latest as l (imei, tenant_id, time, received_at, lat, lon, alt, angle, sats, speed,
                                       ignition, io, quarantined)
    select p_imei, v_dev.tenant_id, r.time, v_now, r.lat, r.lon, r.alt, r.angle, r.sats, r.speed,
           coalesce((select (w.io->>'239')::integer
                     from telemetry.parse_records(p_records, v_now) w
                     where w.valid and w.io->>'239' ~ '^[0-9]{1,9}$'
                     order by w.time desc limit 1), v_latest.ignition),
           r.io, v_dev.quarantined
    from telemetry.parse_records(p_records, v_now) r
    where r.valid
    order by r.time desc
    limit 1
    on conflict (imei) do update
        set tenant_id = excluded.tenant_id, time = excluded.time, received_at = excluded.received_at,
            lat = excluded.lat, lon = excluded.lon, alt = excluded.alt, angle = excluded.angle,
            sats = excluded.sats, speed = excluded.speed, ignition = excluded.ignition, io = excluded.io,
            quarantined = excluded.quarantined
        where excluded.time >= l.time;
    update devices.devices set last_seen = v_now where imei = p_imei;
    if inserted > 0 and not v_dev.quarantined then
        perform core.events_append('device:' || p_imei, 'telemetry.received',
            jsonb_build_object('imei', p_imei, 'tenant_id', v_dev.tenant_id, 'from_time', v_min,
                               'to_time', v_max, 'count', inserted));
    end if;
end $$;
