-- alerts.push_receipts_due: the Expo push tickets whose receipts the worker should fetch now.
-- Callers: rada_worker.
-- Parameters: p_limit (1..1000).
-- Returns notification_id and ticket (the provider_ref Expo gave the message), oldest send first.
-- Raises: RD400 limit_invalid.
-- Invariants: only sent push rows of provider expo, sent at least 15 minutes and at most 24 hours ago (Expo keeps a
-- receipt about a day), whose ticket has no delivery report yet; a receipt Expo has not made yet is simply asked for
-- again on the next run.
create or replace function alerts.push_receipts_due(p_limit integer default 300)
returns table(notification_id bigint, ticket text)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'limit is 1 to 1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    return query
        select n.id, n.provider_ref
        from alerts.notifications n
        where n.channel = 'push' and n.status = 'sent' and n.provider = 'expo'
          and n.sent_at <= now() - interval '15 minutes' and n.sent_at > now() - interval '24 hours'
          and not exists (select 1 from alerts.delivery_reports d
                          where d.provider = n.provider and d.provider_ref = n.provider_ref)
        order by n.sent_at, n.id
        limit p_limit;
end $$;
