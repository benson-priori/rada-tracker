-- payments.assign_unmatched: attach an unmatched payment to one of the tenant's trips by hand.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_assign), p_tenant, p_payment, p_trip, p_reason.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, then
-- feature_off (the package lacks payments);
-- RD404 payment_not_found, trip_not_found; RD409 payment_state, payment_time_outside_trip;
-- RD400 reason_invalid.
-- Invariants: refused when the vehicle was not on that trip at the payment's own time, that is more than
-- payments.stage_window_max() before it started (the longest stage dwell the matcher may be given) or more than
-- 30 minutes after it ended (RD409 payment_time_outside_trip), because the whole value of the number is that it
-- is not guessed. A
-- payment attached by hand becomes assigned, never matched, so every report can separate measured money from
-- stated money. The reason is required, audited, and kept in payments.assignments with who did it, so the
-- trail survives a later reversal. The audit row names the vehicle whose till the money reached (vehicle_was) as
-- well as the trip's, because a hand assignment may move a fare onto another plate. The trip is taken for update and its taken_cents grows by the amount.
-- A member with a vehicle_scope is permission_denied before any lookup (user decision 2026-10-23, the same rule
-- as payments.unmatched_list), so the refusal is the same for any payment and trip and probes nothing.
create or replace function payments.assign_unmatched(p_actor uuid, p_tenant uuid, p_payment uuid, p_trip uuid,
                                                     p_reason text)
returns payments.payment_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_p payments.payments;
    v_t trips.trips;
begin
    if (tenancy.assert_member(p_actor, p_tenant, 'payments_assign')).vehicle_scope is not null then
        raise exception 'a member limited to some vehicles cannot handle unmatched money'
            using errcode = 'RD403', hint = 'permission_denied';
    end if;
    perform billing.require_feature(p_tenant, 'payments');
    select * into v_p from payments.payments p where p.id = p_payment and p.tenant_id = p_tenant for update;
    if v_p.id is null then
        raise exception 'no such payment' using errcode = 'RD404', hint = 'payment_not_found';
    end if;
    if v_p.state <> 'unmatched' then
        raise exception 'the payment is %', v_p.state using errcode = 'RD409', hint = 'payment_state';
    end if;
    if p_reason is null or length(btrim(p_reason)) not between 1 and 200 then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select * into v_t from trips.trips t where t.id = p_trip and t.tenant_id = p_tenant for update;
    if v_t.id is null then
        raise exception 'no such trip' using errcode = 'RD404', hint = 'trip_not_found';
    end if;
    if v_p.trans_time < v_t.started_at - payments.stage_window_max()
       or v_p.trans_time > coalesce(v_t.ended_at, now()) + interval '30 minutes' then
        raise exception 'the vehicle was not on that trip at %', v_p.trans_time
            using errcode = 'RD409', hint = 'payment_time_outside_trip';
    end if;
    update payments.payments p
    set state = 'assigned', vehicle_id = v_t.vehicle_id, trip_id = p_trip, reason = btrim(p_reason),
        updated_at = now()
    where p.id = p_payment;
    update trips.trips t set taken_cents = coalesce(t.taken_cents, 0) + v_p.amount_cents, updated_at = now()
    where t.id = p_trip;
    insert into payments.assignments(tenant_id, payment_id, trip_id, vehicle_id, reason, by_user)
    values (p_tenant, p_payment, p_trip, v_t.vehicle_id, btrim(p_reason), p_actor);
    perform audit.record(p_actor, p_tenant, 'payments.assigned',
                         jsonb_build_object('payment_id', p_payment, 'trip_id', p_trip,
                                            'vehicle_id', v_t.vehicle_id, 'vehicle_was', v_p.vehicle_id,
                                            'amount_cents', v_p.amount_cents,
                                            'reason', btrim(p_reason)));
    return payments.payment_row(p_payment);
end $$;
