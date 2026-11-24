-- payments.job_process_inbox: turn parsed inbox rows into payments exactly once each, then place each waiting
-- payment on its trip once the trips around it are final.
-- Callers: rada_worker, every few seconds.
-- Parameters: p_limit (1..1000, how many rows each phase takes this pass), p_settle (p_stage..6 hours, how far
-- the vehicle's engine cursor must be past a payment before its trip is decided), p_stage (1 minute to
-- payments.stage_window_max(), how long before a departure a fare paid at the stage still belongs to the trip).
-- Raises: RD400 limit_invalid, stage_invalid, settle_invalid.
-- Invariants, in the order they matter:
--  1. Deduplication is on payments.trans_id, which is unique system-wide, with on conflict do nothing. A second
--     confirmation of the same TransID is counted as a duplicate and the inbox row is marked accepted pointing
--     at the payment that already exists. Safaricom retries, and a double-counted fare is money the owner did
--     not take.
--  2. The vehicle is resolved against the payment target in force at the payment's own trans_time, never the
--     one in force now, so a till changed last week does not re-attribute last week's money.
--  3. No vehicle means the payment is stored unmatched with no tenant and stays visible to staff. It is never
--     dropped, because a payment nobody can find is the worst outcome in the system.
--  4. A payment with a vehicle is stored pending and its trip is decided only when the vehicle's engine cursor is
--     p_settle past trans_time. A fare paid at the stage arrives before the engine has written the trip it pays
--     for, and a fare taken in the closing dwell arrives while the previous trip is still live; deciding at once
--     would put the first nowhere and the second on the wrong trip. p_settle must cover the stage window plus
--     the time the engine takes to confirm a departure, so it is refused below p_stage.
--  5. The trip is the one whose window contains trans_time, or else the next trip starting within p_stage
--     from a zone, which is a fare paid at the stage before departure. The payment is taken for update with
--     skip locked and re-checked as pending under the lock, so a reversal, a hand assignment or a second worker
--     cannot race the match; the trip row is taken for update, so two workers cannot both add a fare to it.
--     Only one pass at a time places payments (a transaction advisory lock, tried, never waited on): two passes
--     would lock trips in crossed order and deadlock, rolling back the inbox phase with them. The pass that
--     does not get the lock still accepts inbox rows and leaves the placing to the other.
--  6. A payment still pending a day after trans_time (a tracker that stopped reporting) becomes unmatched, so it
--     reaches the hand-assignment list rather than waiting for ever. When the tracker's data does come and the
--     cursor is p_settle past it, it is placed as a pending one is (payments_expired_loose); with no trip found only
--     its reason changes, to no trip around that time, so it is never taken again and not counted twice.
--  7. A non-positive amount, or a trans_time outside payments.trans_time_plausible of when the body arrived, is
--     stored rejected with a reason rather than matched, because a payment that cannot be placed in time cannot be
--     trusted to a trip.
--  8. Before any of that, a shortcode on Rada's collection list in force at the payment's trans_time
--     (retired_at null or later; no added_at bound, so a row re-routed after its number was listed still counts)
--     makes the payment a collection, with no tenant, vehicle or trip, whichever door it came through. It is never
--     rejected for its time or its size, because it is in Rada's paybill: billing.job_apply_receipts holds it for
--     staff. Only a non-positive or unreadable amount or a missing time rejects it. A billing-door row
--     (daraja_billing) whose shortcode is not on the list never becomes a payment: the inbox row is marked mismatch,
--     not_a_collection_shortcode, and core.collection_shortcode_add sends it back to parsed when the number is
--     listed.
-- Re-running after a crash re-reads the same rows and the unique trans_id makes every repeat a duplicate.
drop function if exists payments.job_process_inbox(integer);
drop function if exists payments.job_process_inbox(integer, interval);
do $$ begin
    if pg_get_function_result(to_regprocedure('payments.job_process_inbox(integer, interval, interval)'))
       not like '%mismatched%' then
        drop function payments.job_process_inbox(integer, interval, interval);
    end if;
end $$;
create or replace function payments.job_process_inbox(p_limit integer default 200,
                                                      p_settle interval default interval '45 minutes',
                                                      p_stage interval default interval '30 minutes')
returns table(pending integer, duplicates integer, rejected integer, matched integer, unmatched integer,
              collected integer, mismatched integer)
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_row record;
    v_amount integer;
    v_time timestamptz;
    v_shortcode text;
    v_ref text;
    v_vehicle uuid;
    v_tenant uuid;
    v_trip uuid;
    v_state text;
    v_reason text;
    v_payment uuid;
    v_pending integer := 0;
    v_duplicates integer := 0;
    v_rejected integer := 0;
    v_matched integer := 0;
    v_unmatched integer := 0;
    v_collected integer := 0;
    v_mismatched integer := 0;
    v_collection boolean;
    v_n integer;
    v_placer boolean;
begin
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1..1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_stage is null or p_stage < interval '1 minute' or p_stage > payments.stage_window_max() then
        raise exception 'the stage window is 1 minute..%', payments.stage_window_max()
            using errcode = 'RD400', hint = 'stage_invalid';
    end if;
    if p_settle is null or p_settle < p_stage or p_settle > interval '6 hours' then
        raise exception 'the settle interval is the stage window..6 hours' using errcode = 'RD400',
            hint = 'settle_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);

    for v_row in
        select i.id, i.trans_id, i.parsed, i.received_at, i.source
        from payments.inbox i
        where i.status = 'parsed'
        order by i.received_at
        limit p_limit
        for update of i skip locked
    loop
        v_vehicle := null;
        v_tenant := null;
        v_reason := null;
        begin
            v_amount := (v_row.parsed ->> 'amount_cents')::integer;
            v_time := (v_row.parsed ->> 'trans_time')::timestamptz;
        exception when others then
            v_amount := null;
            v_time := null;
        end;
        v_shortcode := v_row.parsed ->> 'shortcode';
        v_ref := nullif(btrim(coalesce(v_row.parsed ->> 'account_ref', '')), '');
        v_collection := exists (
            select 1 from core.collection_shortcodes c
            where c.shortcode = v_shortcode
              and (c.retired_at is null or coalesce(v_time, v_row.received_at) < c.retired_at));

        if v_row.source = 'daraja_billing' and not v_collection then
            update payments.inbox i set status = 'mismatch', error = 'not_a_collection_shortcode', processed_at = now()
            where i.id = v_row.id;
            v_mismatched := v_mismatched + 1;
            continue;
        end if;

        if v_collection and v_amount >= 1 and v_time is not null then
            v_state := 'collection';
        elsif v_amount is null or v_amount < 1 or v_amount > 10000000 or v_time is null
           or not payments.trans_time_plausible(v_time, v_row.received_at) then
            v_state := 'rejected';
            v_reason := case when v_amount is null or v_amount < 1 or v_amount > 10000000
                             then 'amount out of range' else 'transaction time too far from arrival' end;
            v_amount := greatest(1, least(coalesce(v_amount, 1), 10000000));
            v_time := coalesce(v_time, v_row.received_at);
        else
            select p.vehicle_id, p.tenant_id into v_vehicle, v_tenant
            from fleet.vehicle_by_payment_target(v_shortcode, v_ref, v_time) p;
            if v_vehicle is null then
                v_state := 'unmatched';
                v_reason := 'no vehicle for that shortcode at that time';
            else
                v_state := 'pending';
            end if;
        end if;

        insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day,
                                      shortcode, account_ref, payer_masked, vehicle_id, trip_id, state, reason,
                                      inbox_id)
        values (v_tenant, v_row.trans_id,
                case when v_row.source in ('daraja_c2b', 'daraja_billing', 'sms') then v_row.source else 'manual' end,
                v_amount, v_time, core.operating_day(v_time), v_shortcode, left(v_ref, 40),
                left(v_row.parsed ->> 'payer_masked', 20), v_vehicle, null, v_state, v_reason, v_row.id)
        on conflict (trans_id) do nothing
        returning id into v_payment;

        if v_payment is null then
            select p.id into v_payment from payments.payments p where p.trans_id = v_row.trans_id;
            v_duplicates := v_duplicates + 1;
        elsif v_state = 'pending' then
            v_pending := v_pending + 1;
        elsif v_state = 'unmatched' then
            v_unmatched := v_unmatched + 1;
        elsif v_state = 'collection' then
            v_collected := v_collected + 1;
        else
            v_rejected := v_rejected + 1;
        end if;
        update payments.inbox i set status = 'accepted', payment_id = v_payment, processed_at = now()
        where i.id = v_row.id;
    end loop;

    v_placer := pg_try_advisory_xact_lock(hashtextextended('payments.job_process_inbox', 0));

    for v_row in
        select p.id, p.vehicle_id, p.trans_time, p.amount_cents, p.state
        from payments.payments p
        where v_placer
          and p.id = any (array(
              select w.id from (
                  select q.id, q.trans_time from payments.payments q
                  join trips.engine_states s on s.vehicle_id = q.vehicle_id
                  where q.state = 'pending' and q.trans_time <= s.cursor_time - p_settle
                  union all
                  select q.id, q.trans_time from payments.payments q
                  join trips.engine_states s on s.vehicle_id = q.vehicle_id
                  where q.state = 'unmatched' and q.trip_id is null and q.reason = 'no trip data for that time'
                    and q.trans_time <= s.cursor_time - p_settle) w
              order by w.trans_time
              limit p_limit))
          and (p.state = 'pending'
               or (p.state = 'unmatched' and p.trip_id is null and p.reason = 'no trip data for that time'))
        order by p.trans_time
        for update of p skip locked
    loop
        v_trip := null;
        select t.id into v_trip from trips.trips t
        where t.vehicle_id = v_row.vehicle_id and t.started_at <= v_row.trans_time
          and (t.ended_at is null or t.ended_at >= v_row.trans_time)
        order by t.started_at desc limit 1
        for update;
        if v_trip is null then
            select t.id into v_trip from trips.trips t
            where t.vehicle_id = v_row.vehicle_id and t.started_at > v_row.trans_time
              and t.started_at <= v_row.trans_time + p_stage and t.start_zone is not null
            order by t.started_at limit 1
            for update;
        end if;
        if v_trip is null then
            update payments.payments p set state = 'unmatched', reason = 'no trip around that time', updated_at = now()
            where p.id = v_row.id;
            if v_row.state = 'pending' then
                v_unmatched := v_unmatched + 1;
            end if;
        else
            update payments.payments p set state = 'matched', trip_id = v_trip, reason = null, updated_at = now()
            where p.id = v_row.id;
            update trips.trips t set taken_cents = coalesce(t.taken_cents, 0) + v_row.amount_cents, updated_at = now()
            where t.id = v_trip;
            v_matched := v_matched + 1;
        end if;
    end loop;

    with expired as (
        select p.id from payments.payments p
        where p.state = 'pending' and p.trans_time < now() - interval '1 day'
        order by p.trans_time
        limit p_limit
        for update of p skip locked
    )
    update payments.payments p set state = 'unmatched', reason = 'no trip data for that time', updated_at = now()
    from expired e where p.id = e.id;
    get diagnostics v_n = row_count;
    v_unmatched := v_unmatched + v_n;

    return query select v_pending, v_duplicates, v_rejected, v_matched, v_unmatched, v_collected, v_mismatched;
end $$;
