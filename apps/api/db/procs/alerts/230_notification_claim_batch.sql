-- alerts.notification_claim_batch: hand the worker the notifications it may send now, with where to send them.
-- Callers: rada_worker.
-- Parameters: p_worker (1..64 characters of [A-Za-z0-9:_.-]), p_limit (1..500 rows looked at), p_lease_seconds
-- (30..900).
-- Returns the claimed rows only, each with idempotency_key ntf:<id>, the recipient's phone as destination, and
-- claim_token, which notification_begin_send and notification_mark require.
-- Raises: RD400 worker_invalid, limit_invalid, lease_invalid.
-- Invariants:
--  1. Claimable: queued, or parked with a not_before that has passed, and not expired. During quiet hours only
--     critical rows are claimable. Rows are taken in not_before order with skip locked, so two workers never hold
--     one row and neither waits on the other.
--  2. Under the row lock each candidate is judged in this order. A row for an alert since closed in the app:
--     resolved gives failed alert_resolved, and acknowledged gives failed alert_acknowledged unless the row is
--     critical, which still goes out, so a stale message spends no SMS. A recipient who is no longer an active member
--     or an active user: failed recipient_inactive. A row queued by notify_members whose recipient is no longer
--     alerts.recipient_entitled to it (the role lost the permission, or payments_view for a money alert's row, or
--     the scope lost the plate): failed recipient_out_of_scope. A row is about a money alert when its alert's kind is
--     alerts.is_money_kind; a row with no alert never is. A row whose alert's kind the recipient has since turned off
--     for themselves (alerts.member_muted): failed recipient_muted. A push row goes to identity.push_destination, the rule
--     notify_members queued it by (the newest live push token of the recipient's active devices that still hold a
--     live mobile session); none, because the phone's session ended while the row waited: failed no_push_token,
--     since the SMS row beside it carries the message. An sms row with no phone: parked no_contact for an hour, so
--     adding a phone releases it. An sms row that has never held a slot of the tenant's daily cap takes one now;
--     over the cap it is parked tenant_cap until the next operating day. Otherwise it is claimed under a new token,
--     so a claim the sweep took back and a later claim can never both pass the send fence, whatever the worker
--     names are.
--  3. A slot is taken once per notification (cap_day), so a retried row is never counted twice.
--  4. The destination is read at claim time and returned, never stored; a push row keeps the device it went to.
--  5. The day counters of every tenant the batch may charge are locked first, in tenant order, before any row is
--     judged. Two workers whose batches span the same tenants in different orders would otherwise each hold one
--     counter and wait on the other's, and one of them would deadlock.
drop function if exists alerts.notification_claim_batch(text, integer, integer);
create or replace function alerts.notification_claim_batch(p_worker text, p_limit integer default 50,
                                                           p_lease_seconds integer default 120)
returns table(id bigint, tenant_id uuid, user_id uuid, channel text, template text, params jsonb, attempts integer,
              alert_id uuid, idempotency_key text, destination text, claim_token bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_n alerts.notifications;
    v_quiet boolean;
    v_day date := core.operating_day(now());
    v_phone text;
    v_active boolean;
    v_entitled boolean;
    v_ids bigint[];
    v_closed text;
    v_money boolean;
    v_kind text;
    v_push_device uuid;
begin
    if p_worker is null or p_worker !~ '^[A-Za-z0-9:_.-]{1,64}$' then
        raise exception 'worker is 1 to 64 characters of [A-Za-z0-9:_.-]' using errcode = 'RD400',
            hint = 'worker_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 500 then
        raise exception 'limit is 1 to 500' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_lease_seconds is null or p_lease_seconds not between 30 and 900 then
        raise exception 'lease is 30 to 900 seconds' using errcode = 'RD400', hint = 'lease_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    v_quiet := alerts.in_quiet_hours(now());

    select coalesce(array_agg(c.id order by c.not_before, c.id), '{}') into v_ids from (
        select n.id, n.not_before from alerts.notifications n
        where n.status in ('queued', 'parked') and n.not_before <= now() and n.expires_at > now()
          and (not v_quiet or n.severity = 'critical')
        order by n.not_before, n.id
        limit p_limit
        for update skip locked) c;
    insert into alerts.tenant_days as d(tenant_id, day)
    select distinct n.tenant_id, v_day from alerts.notifications n
    where n.id = any(v_ids) and n.channel = 'sms' and n.cap_day is null
    order by 1
    on conflict on constraint tenant_days_pkey do nothing;
    perform 1 from alerts.tenant_days d
    where d.day = v_day
      and d.tenant_id in (select n.tenant_id from alerts.notifications n
                          where n.id = any(v_ids) and n.channel = 'sms' and n.cap_day is null)
    order by d.tenant_id
    for update;

    for v_n in
        select * from alerts.notifications n where n.id = any(v_ids) order by n.not_before, n.id
    loop
        select case when a.status = 'resolved' then 'alert_resolved'
                    when a.status = 'acknowledged' and v_n.severity <> 'critical' then 'alert_acknowledged' end,
               alerts.is_money_kind(a.kind), a.kind
        into v_closed, v_money, v_kind
        from alerts.alerts a where a.id = v_n.alert_id;
        if v_closed is not null then
            update alerts.notifications n
            set status = 'failed', last_error = v_closed, updated_at = now()
            where n.id = v_n.id;
            continue;
        end if;
        select u.phone, u.status = 'active' and m.status = 'active',
               v_n.permission is null
               or alerts.recipient_entitled(m.role, m.vehicle_scope, v_n.permission,
                                            (select v.plate from fleet.vehicles v where v.id = v_n.vehicle_id),
                                            coalesce(v_money, false))
        into v_phone, v_active, v_entitled
        from identity.users u
        left join tenancy.memberships m on m.tenant_id = v_n.tenant_id and m.user_id = u.id
        where u.id = v_n.user_id;
        if not coalesce(v_active, false) then
            update alerts.notifications n
            set status = 'failed', last_error = 'recipient_inactive', updated_at = now()
            where n.id = v_n.id;
            continue;
        end if;
        if not coalesce(v_entitled, false) then
            update alerts.notifications n
            set status = 'failed', last_error = 'recipient_out_of_scope', updated_at = now()
            where n.id = v_n.id;
            continue;
        end if;
        if alerts.member_muted(v_n.tenant_id, v_n.user_id, v_kind) then
            update alerts.notifications n
            set status = 'failed', last_error = 'recipient_muted', updated_at = now()
            where n.id = v_n.id;
            continue;
        end if;
        v_push_device := null;
        if v_n.channel = 'push' then
            select p.token, p.device_id into v_phone, v_push_device from identity.push_destination(v_n.user_id) p;
            if v_phone is null then
                update alerts.notifications n
                set status = 'failed', last_error = 'no_push_token', updated_at = now()
                where n.id = v_n.id;
                continue;
            end if;
        elsif v_phone is null then
            update alerts.notifications n
            set status = 'parked', last_error = 'no_contact', not_before = now() + interval '1 hour',
                updated_at = now()
            where n.id = v_n.id;
            continue;
        end if;
        if v_n.channel = 'sms' and v_n.cap_day is null then
            update alerts.tenant_days d set sms_count = d.sms_count + 1
            where d.tenant_id = v_n.tenant_id and d.day = v_day
              and d.sms_count < alerts.tenant_sms_cap(v_n.tenant_id);
            if not found then
                update alerts.notifications n
                set status = 'parked', last_error = 'tenant_cap', not_before = alerts.next_opday_start(now()),
                    updated_at = now()
                where n.id = v_n.id;
                continue;
            end if;
            v_n.cap_day := v_day;
        end if;

        update alerts.notifications n
        set status = 'claimed', claimed_by = p_worker, claimed_at = now(),
            lease_until = now() + make_interval(secs => p_lease_seconds), send_started_at = null,
            cap_day = v_n.cap_day, claim_seq = nextval('alerts.notification_claims'),
            push_device_id = coalesce(v_push_device, n.push_device_id), updated_at = now()
        where n.id = v_n.id
        returning n.claim_seq into claim_token;
        id := v_n.id;
        tenant_id := v_n.tenant_id;
        user_id := v_n.user_id;
        channel := v_n.channel;
        template := v_n.template;
        params := v_n.params;
        attempts := v_n.attempts;
        alert_id := v_n.alert_id;
        idempotency_key := 'ntf:' || v_n.id::text;
        destination := v_phone;
        return next;
    end loop;
end $$;
