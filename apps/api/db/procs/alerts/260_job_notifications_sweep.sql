-- alerts.job_notifications_sweep: release lapsed claims and expire stale notifications.
-- Callers: rada_worker, every minute or so.
-- Returns how many claims were requeued, how many became unknown, and how many rows expired.
-- Invariants:
--  1. A lapsed claim without begin_send provably sent nothing: it is queued again at once and no attempt is
--     counted. Its expiry still bounds a row that keeps killing its worker.
--  2. A lapsed claim after begin_send may have reached the provider: it becomes unknown (claim_expired), counts
--     the attempt, and is never resent. Its worker may still record the true outcome.
--  3. A queued or parked row past expires_at becomes expired.
--  4. Rows another transaction holds are skipped, never waited on, and each kind is capped at 5000 rows a call,
--     so one sweep after a long outage stays short and the next call takes the rest.
create or replace function alerts.job_notifications_sweep()
returns table(requeued integer, unknown integer, expired integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);

    with due as (
        select n.id from alerts.notifications n
        where n.status = 'claimed' and n.lease_until < now() and n.send_started_at is null
        order by n.lease_until
        limit 5000
        for update skip locked
    )
    update alerts.notifications n
    set status = 'queued', not_before = now(), lease_until = null, last_outcome = null, updated_at = now()
    from due where n.id = due.id;
    get diagnostics requeued = row_count;

    with due as (
        select n.id from alerts.notifications n
        where n.status = 'claimed' and n.lease_until < now() and n.send_started_at is not null
        order by n.lease_until
        limit 5000
        for update skip locked
    )
    update alerts.notifications n
    set status = 'unknown', last_error = 'claim_expired', last_outcome = null, attempts = n.attempts + 1,
        lease_until = null, updated_at = now()
    from due where n.id = due.id;
    get diagnostics unknown = row_count;

    with due as (
        select n.id from alerts.notifications n
        where n.status in ('queued', 'parked') and n.expires_at <= now()
        order by n.expires_at
        limit 5000
        for update skip locked
    )
    update alerts.notifications n
    set status = 'expired', last_error = 'expired', updated_at = now()
    from due where n.id = due.id;
    get diagnostics expired = row_count;

    return next;
end $$;
