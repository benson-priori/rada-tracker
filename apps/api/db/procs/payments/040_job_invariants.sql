-- payments.job_invariants: the things that must be true about a day's money and the pipeline that judges it.
-- Callers: rada_worker (the ops canary and the morning check).
-- Parameters: p_day (an operating day; defaults to yesterday's, because today's is still arriving).
-- Raises: nothing. It reports rather than raises: a canary that cannot report is worse than a failing
-- invariant, and the ops side decides what to page on.
-- Invariants checked (the first four for p_day, the last two as of now, whatever the day):
--  inbox_accounted     every inbox row of the day reached a terminal state, so nothing is stuck in new or parsed.
--  trans_ids_match     the number of DISTINCT TransIDs among accepted rows equals the number of payments.
--                      Distinct, because Safaricom retries confirmations and a retry is not a missing payment.
--  trip_totals         every trip's taken_cents equals the sum of its matched and assigned payments, which is the
--                      number the owner is shown.
--  vehicle_day_totals  every tenant's and vehicle's row of the day in trips.vehicle_days equals its closed trips
--                      summed, which is what the reports and the reckoning read; a missing row counts as zeros.
--  inbox_stuck         no inbox row has waited longer than payments.inbox_stuck_after() (15 minutes) in new or
--                      parsed: the parser or the matcher has stopped, and until it runs nothing judges payments.
--  pending_overdue     no payment has been pending more than 25 hours: the matcher expires them at 24, so one
--                      older than that means the job is not running.
create or replace function payments.job_invariants(p_day date default null)
returns table(name text, ok boolean, detail jsonb)
language plpgsql stable
security definer set search_path = pg_catalog, payments
as $$
declare
    v_day date := coalesce(p_day, core.operating_day(now()) - 1);
    v_from timestamptz;
    v_to timestamptz;
    v_stuck bigint;
    v_trans bigint;
    v_payments bigint;
    v_bad_trips bigint;
    v_count bigint;
    v_oldest timestamptz;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select b.start_at, b.end_at into v_from, v_to from core.operating_day_bounds(v_day) b;

    select count(*) into v_stuck from payments.inbox i
    where i.received_at >= v_from and i.received_at < v_to and i.status in ('new', 'parsed');
    return query select 'inbox_accounted'::text, v_stuck = 0,
                        jsonb_build_object('day', v_day, 'stuck', v_stuck);

    select count(distinct i.trans_id) into v_trans from payments.inbox i
    where i.received_at >= v_from and i.received_at < v_to and i.status = 'accepted' and i.trans_id is not null;
    select count(*) into v_payments from payments.payments p where p.operating_day = v_day;
    return query select 'trans_ids_match'::text, v_trans = v_payments,
                        jsonb_build_object('day', v_day, 'distinct_trans_ids', v_trans, 'payments', v_payments);

    select count(*) into v_bad_trips from trips.trips t
    where t.operating_day = v_day
      and coalesce(t.taken_cents, 0) <> coalesce((select sum(p.amount_cents) from payments.payments p
                                                  where p.trip_id = t.id and p.state in ('matched', 'assigned')), 0);
    return query select 'trip_totals'::text, v_bad_trips = 0,
                        jsonb_build_object('day', v_day, 'trips_out_of_step', v_bad_trips);

    select count(*) into v_count
    from (select t.tenant_id, t.vehicle_id, count(*) as trips,
                 count(*) filter (where trips.is_paid_run(t.close_reason)) as paid_runs,
                 coalesce(sum(t.expected_cents) filter (where trips.is_paid_run(t.close_reason)), 0) as expected_cents,
                 coalesce(sum(t.distance_m), 0) as distance_m,
                 coalesce(sum(t.distance_m) filter (where trips.is_paid_run(t.close_reason)), 0) as paid_distance_m,
                 coalesce(sum(t.taken_cents), 0) as taken_cents
          from trips.trips t
          where t.operating_day = v_day and t.status <> 'live'
          group by t.tenant_id, t.vehicle_id) a
    full join (select d.tenant_id, d.vehicle_id, d.trips, d.paid_runs, d.expected_cents, d.distance_m,
                      d.paid_distance_m, d.taken_cents
               from trips.vehicle_days d where d.operating_day = v_day) d
      on d.tenant_id = a.tenant_id and d.vehicle_id = a.vehicle_id
    where (coalesce(a.trips, 0), coalesce(a.paid_runs, 0), coalesce(a.expected_cents, 0), coalesce(a.distance_m, 0),
           coalesce(a.paid_distance_m, 0), coalesce(a.taken_cents, 0))
          is distinct from
          (coalesce(d.trips, 0), coalesce(d.paid_runs, 0), coalesce(d.expected_cents, 0), coalesce(d.distance_m, 0),
           coalesce(d.paid_distance_m, 0), coalesce(d.taken_cents, 0));
    return query select 'vehicle_day_totals'::text, v_count = 0,
                        jsonb_build_object('day', v_day, 'vehicle_days_out_of_step', v_count);

    select count(*), min(i.received_at) into v_count, v_oldest from payments.inbox i
    where i.status in ('new', 'parsed') and i.received_at < now() - payments.inbox_stuck_after();
    return query select 'inbox_stuck'::text, v_count = 0,
                        jsonb_build_object('stuck', v_count, 'oldest_received_at', v_oldest);

    select count(*), min(p.trans_time) into v_count, v_oldest from payments.payments p
    where p.state = 'pending' and p.trans_time < now() - interval '25 hours';
    return query select 'pending_overdue'::text, v_count = 0,
                        jsonb_build_object('overdue', v_count, 'oldest_trans_time', v_oldest);
end $$;
