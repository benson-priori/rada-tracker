-- alerts.job_trip_payment_alerts: the first alert rules, about paid runs that took no M-Pesa or too little.
-- Callers: rada_worker, every few minutes.
-- Parameters: p_grace (5 minutes..6 hours, how long a payment may lag the trip's end), p_lookback (1..48 hours and
-- longer than the grace), p_low_ratio (0.1..0.9 of the published expected takings).
-- Returns trip counts: no_payment and low_payment raised, target_missing skipped, waiting left for a later run.
-- Raises: RD400 window_invalid, ratio_invalid.
-- Invariants:
--  1. A trip is considered when it is a paid run (trips.is_paid_run), of an active tenant whose package has both
--     alerts and payments (the alerts carry takings), ended between now() - p_lookback and now() - p_grace, and has
--     not raised no_payment or low_payment yet, and is not a history trip (trips.is_history: nobody paid through
--     Rada before Rada served the vehicle). A tenant without them raises nothing and is not counted; the
--     lookback stops a backfill when it upgrades. The package is read once per tenant with such a trip, never once
--     per trip: feature_enabled runs several queries, and per trip a run at 1,000 tenants took 100 s.
--  2. A trip with no payment target in force when it started is skipped, and counted on every run. Its vehicle gets
--     one payment_target_missing alert (info) per lapse: the key names the vehicle and the target that lapsed
--     last before the trip (or never), so a resolve during the same lapse holds, and a till that lapses again
--     after a fix is a new alert.
--  3. A trip is not judged while the money may still be on its way: an inbox row received by ended_at + p_grace
--     is still new or parsed; no inbox row at all arrived after that instant (no proof the callback path was alive
--     past it); or the vehicle has a payment still pending at or before ended_at. A row that has waited longer than
--     payments.inbox_stuck_after() while a row received after it has a verdict is stuck, not in flight: it holds
--     back nobody, because one bad body must not silence every tenant, and payments.job_invariants reports it
--     (inbox_stuck). While no later row has a verdict the parser may be down, so the row still holds trips back.
--  4. Judged: no takings raise no_payment (warning); takings under p_low_ratio of a published expected_cents
--     raise low_payment (info). Only the first alert of a kind for a vehicle in an operating day notifies anyone.
--  5. Runs serialise on a transaction advisory lock; a run that finds it held returns zeros.
--  6. A trip still waiting when it leaves the lookback is never judged, on purpose: the alert would be news to
--     nobody after a long outage, and the waiting count is what ops watch.
--  7. While a tenant's first automatic zone set is younger than alerts.settings.auto_zones_hold_days, its
--     no_payment and low_payment alerts are raised but notify nobody: the termini they are judged against were
--     learned, not drawn, and the owner gets those days to see the trips and correct the zones before any SMS. An
--     alert raised during the hold never counts as the day's first, so the first one after it still notifies.
create or replace function alerts.job_trip_payment_alerts(p_grace interval default interval '30 minutes',
                                                          p_lookback interval default interval '12 hours',
                                                          p_low_ratio numeric default 0.5)
returns table(no_payment integer, low_payment integer, target_missing integer, waiting integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_t record;
    v_unprocessed timestamptz;
    v_latest timestamptz;
    v_cut timestamptz;
    v_kind text;
    v_ended text;
    v_lapsed uuid;
    v_key text;
    v_hold interval;
begin
    if p_grace is null or p_lookback is null or p_grace not between interval '5 minutes' and interval '6 hours'
       or p_lookback not between interval '1 hour' and interval '48 hours' or p_lookback <= p_grace then
        raise exception 'grace 5 minutes to 6 hours, lookback 1 to 48 hours and longer than the grace'
            using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_low_ratio is null or p_low_ratio not between 0.1 and 0.9 then
        raise exception 'ratio is 0.1 to 0.9' using errcode = 'RD400', hint = 'ratio_invalid';
    end if;
    no_payment := 0;
    low_payment := 0;
    target_missing := 0;
    waiting := 0;
    if not pg_try_advisory_xact_lock(hashtextextended('alerts.job_trip_payment_alerts', 0)) then
        return next;
        return;
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select min(i.received_at) into v_unprocessed from payments.inbox i
    where i.status in ('new', 'parsed')
      and (i.received_at >= now() - payments.inbox_stuck_after()
           or not exists (select 1 from payments.inbox j
                          where j.received_at > i.received_at and j.status not in ('new', 'parsed')));
    select max(i.received_at) into v_latest from payments.inbox i;
    select make_interval(days => s.auto_zones_hold_days) into v_hold from alerts.settings s where s.id;

    for v_t in
        with candidate as materialized (
            select t.id, t.tenant_id, t.vehicle_id, t.started_at, t.ended_at, t.operating_day, t.route_key,
                   t.expected_cents, coalesce(t.taken_cents, 0) as taken_cents
            from trips.trips t
            where t.ended_at between now() - p_lookback and now() - p_grace
              and t.status <> 'live' and trips.is_paid_run(t.close_reason)
              and not trips.is_history(t.vehicle_id, t.started_at)
              and not exists (select 1 from alerts.alerts a
                              where a.tenant_id = t.tenant_id
                                and a.dedupe_key in ('no_payment:' || t.id::text, 'low_payment:' || t.id::text))
        ), gated as materialized (
            select tn.id,
                   (select min(zs.published_at) from fleet.zone_sets zs
                    where zs.tenant_id = tn.id and zs.origin = 'auto') + v_hold as held_until
            from tenancy.tenants tn
            where tn.id in (select c.tenant_id from candidate c) and tn.status = 'active'
              and coalesce(billing.feature_enabled(tn.id, 'alerts'), false)
              and coalesce(billing.feature_enabled(tn.id, 'payments'), false)
        )
        select t.id, t.tenant_id, t.vehicle_id, t.started_at, t.ended_at, t.operating_day, t.route_key,
               t.expected_cents, t.taken_cents, v.plate, coalesce(g.held_until > now(), false) as held, g.held_until
        from candidate t
        join gated g on g.id = t.tenant_id
        join fleet.vehicles v on v.id = t.vehicle_id
        order by t.ended_at, t.id
    loop
        if not exists (select 1 from fleet.vehicle_payment_targets pt
                       where pt.vehicle_id = v_t.vehicle_id and pt.effective_from <= v_t.started_at
                         and (pt.effective_to is null or pt.effective_to > v_t.started_at)) then
            target_missing := target_missing + 1;
            select pt.id into v_lapsed from fleet.vehicle_payment_targets pt
            where pt.vehicle_id = v_t.vehicle_id and pt.effective_to <= v_t.started_at
            order by pt.effective_to desc, pt.id
            limit 1;
            v_key := 'payment_target_missing:' || v_t.vehicle_id::text || ':' || coalesce(v_lapsed::text, 'never');
            if not exists (select 1 from alerts.alerts a where a.tenant_id = v_t.tenant_id and a.dedupe_key = v_key) then
                perform alerts.raise_alert(
                    v_t.tenant_id, 'payment_target_missing', 'info', v_key,
                    v_t.plate || ': no till or paybill set, so fares cannot be checked',
                    'Trips are recorded, but payments cannot be matched to them until a till or paybill is set.',
                    v_t.vehicle_id, null, jsonb_build_object('first_trip_id', v_t.id, 'lapsed_target_id', v_lapsed));
            end if;
            continue;
        end if;

        v_cut := v_t.ended_at + p_grace;
        if v_unprocessed <= v_cut or v_latest is null or v_latest <= v_cut
           or exists (select 1 from payments.payments p
                      where p.vehicle_id = v_t.vehicle_id and p.state = 'pending' and p.trans_time <= v_t.ended_at) then
            waiting := waiting + 1;
            continue;
        end if;

        if v_t.taken_cents = 0 then
            v_kind := 'no_payment';
        elsif v_t.expected_cents > 0 and v_t.taken_cents < p_low_ratio * v_t.expected_cents then
            v_kind := 'low_payment';
        else
            continue;
        end if;
        v_ended := to_char(v_t.ended_at at time zone 'Africa/Nairobi', 'HH24:MI');
        perform alerts.raise_alert(
            v_t.tenant_id, v_kind, case v_kind when 'no_payment' then 'warning' else 'info' end,
            v_kind || ':' || v_t.id::text,
            case v_kind when 'no_payment' then v_t.plate || ': no M-Pesa on the trip that ended at ' || v_ended
                        else v_t.plate || ': low M-Pesa on the trip that ended at ' || v_ended end,
            case v_kind when 'no_payment' then 'No fare was paid by M-Pesa on this trip.'
                        else 'M-Pesa takings were under ' || round(p_low_ratio * 100)::text
                             || ' % of what this route usually takes at this time.' end,
            v_t.vehicle_id, v_t.id,
            jsonb_build_object('route_key', v_t.route_key, 'ended_at', v_t.ended_at,
                               'taken_cents', v_t.taken_cents, 'expected_cents', v_t.expected_cents),
            not v_t.held and not exists (select 1 from alerts.alerts a
                        where a.tenant_id = v_t.tenant_id and a.kind = v_kind and a.vehicle_id = v_t.vehicle_id
                          and a.operating_day = v_t.operating_day
                          and (v_t.held_until is null or a.raised_at >= v_t.held_until)));
        if v_kind = 'no_payment' then
            no_payment := no_payment + 1;
        else
            low_payment := low_payment + 1;
        end if;
    end loop;
    return next;
end $$;
