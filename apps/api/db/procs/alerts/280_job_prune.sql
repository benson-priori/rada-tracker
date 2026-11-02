-- alerts.job_prune: delete finished notifications and settled SMS reservations older than p_keep, and delivery
-- reports no notification holds after 7 days.
-- Callers: rada_worker, daily (repeated while a call returns p_limit in any column).
-- Parameters: p_keep (7 to 730 days); p_limit (1..100000 rows of each kind per call).
-- Returns how many notifications, reservations and delivery reports were deleted.
-- Raises: RD400 window_invalid, limit_invalid.
-- Invariants: only terminal notifications (sent, failed, unknown, expired) and settled reservations go; anything a
-- worker may still act on stays, and the page's condition is checked again on the row being deleted: a late mark
-- can still move an unknown notification and a retry requeue it, and a reserve re-opens a settled key, so a row
-- that moved while the call waited on it is kept. Alerts are never pruned: they are the tenant's history. A settled reservation
-- older than p_keep is far past any settle retry, so deleting it cannot turn a retried settle into a second
-- message. A report goes 7 days after its last arrival once no notification holds its ref: an OTP's report from the
-- start, a notification's once the notification itself is pruned (it goes first, so in the same call unless that
-- call already deleted p_limit reports). 7 days is far past a report that beats its mark, and it bounds a flood of
-- refs that match nothing. One call deletes at most p_limit rows of each kind, so it is a short write: a long one
-- would hold the cluster-wide outbox horizon and stall every consumer behind it. A page of notifications or
-- reservations is chosen first and deleted through the primary key (`= any(array(...))`), so a call reads the page,
-- not the table: `in (select ... limit)` can hash-join over a scan of the whole table on every call. The keep's
-- bounds are in days, since an interval compare counts a month as 30 days (`interval '2 years'` is 720).
drop function if exists alerts.job_prune(interval);
create or replace function alerts.job_prune(p_keep interval default interval '90 days',
                                            p_limit integer default 10000)
returns table(notifications bigint, reservations bigint, reports bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    if p_keep is null or p_keep not between interval '7 days' and interval '730 days' then
        raise exception 'keep 7 to 730 days' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    delete from alerts.notifications n
    where n.id = any(array(select x.id from alerts.notifications x
                           where x.status in ('sent', 'failed', 'unknown', 'expired') and x.updated_at < now() - p_keep
                           limit p_limit))
      and n.status in ('sent', 'failed', 'unknown', 'expired') and n.updated_at < now() - p_keep;
    get diagnostics notifications = row_count;
    delete from alerts.sms_reservations r
    where r.key = any(array(select x.key from alerts.sms_reservations x
                            where x.status = 'settled' and x.settled_at < now() - p_keep
                            limit p_limit))
      and r.status = 'settled' and r.settled_at < now() - p_keep;
    get diagnostics reservations = row_count;
    delete from alerts.delivery_reports d
    where (d.provider, d.provider_ref) in (
        select x.provider, x.provider_ref from alerts.delivery_reports x
        where x.last_at < now() - interval '7 days'
          and not exists (select 1 from alerts.notifications n
                          where n.provider = x.provider and n.provider_ref = x.provider_ref)
        limit p_limit);
    get diagnostics reports = row_count;
    return next;
end $$;
