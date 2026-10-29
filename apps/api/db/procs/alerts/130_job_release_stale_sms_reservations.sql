-- alerts.job_release_stale_sms_reservations: settle reservations whose process died mid-send.
-- Callers: rada_worker, every few minutes.
-- Parameters: p_older_than (1 minute..1 day): how old an open reservation must be to count as abandoned.
-- Raises: RD400 window_invalid.
-- Invariants: an abandoned send may have reached the phone, so it is settled indeterminate and its estimate counts
-- as spent, with one message, on the day it was reserved. The key is left settled, so a late settle for it is a
-- no-op. A reservation another transaction holds is skipped and taken on the next run; at most 1000 per run.
create or replace function alerts.job_release_stale_sms_reservations(p_older_than interval default interval '15 minutes')
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_r record;
    v_n integer := 0;
begin
    if p_older_than is null or p_older_than < interval '1 minute' or p_older_than > interval '1 day' then
        raise exception 'the window is 1 minute..1 day' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    for v_r in
        select r.key, r.day, r.estimate_cents, r.class = 'otp' as otp
        from alerts.sms_reservations r
        where r.status = 'open' and r.reserved_at < now() - p_older_than
        order by r.reserved_at
        limit 1000
        for update skip locked
    loop
        update alerts.sms_reservations r
        set status = 'settled', outcome = 'indeterminate', settled_at = now()
        where r.key = v_r.key;
        update alerts.sms_days d
        set reserved_cents = d.reserved_cents - v_r.estimate_cents, reserved_count = d.reserved_count - 1,
            spent_cents = d.spent_cents + v_r.estimate_cents, messages = d.messages + 1,
            otp_reserved_cents = d.otp_reserved_cents - case when v_r.otp then v_r.estimate_cents else 0 end,
            otp_reserved_count = d.otp_reserved_count - case when v_r.otp then 1 else 0 end,
            otp_spent_cents = d.otp_spent_cents + case when v_r.otp then v_r.estimate_cents else 0 end,
            otp_messages = d.otp_messages + case when v_r.otp then 1 else 0 end,
            updated_at = now()
        where d.day = v_r.day;
        v_n := v_n + 1;
    end loop;
    return v_n;
end $$;
