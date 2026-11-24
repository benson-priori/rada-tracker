-- payments.inbox_stuck_list: inbox rows the webhook never judged, for the sweeper to parse again.
-- Callers: rada_worker (the stuck-inbox sweeper, then inbox_mark_parsed, _unparseable or _mismatch).
-- Parameters: p_limit, 1..500 rows (default 100).
-- Raises: RD400 limit_invalid.
-- Invariants: only rows still `new` for longer than payments.inbox_stuck_after(), so a body the webhook is judging
-- right now is left to it; oldest first, where a row the sweeper set aside (payments.inbox_sweep_failed) counts from
-- the moment it was set aside, so it lists after every row stuck before then and the rows that never get a verdict
-- cannot hold the newer ones back. Rows are locked `skip locked` for the caller's transaction, so two sweepers
-- that list and mark in one transaction never take the same row; outside one, the marks still refuse a second
-- verdict (inbox_state). Read-only: the raw bytes are evidence and are never changed.
create or replace function payments.inbox_stuck_list(p_limit integer default 100)
returns table(id bigint, source text, raw bytea, headers jsonb, peer text, received_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_limit is null or p_limit not between 1 and 500 then
        raise exception 'the limit is 1..500' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
        select i.id, i.source, i.raw, i.headers, i.peer, i.received_at
        from payments.inbox i
        where i.status = 'new' and i.received_at < now() - payments.inbox_stuck_after()
        order by coalesce(i.swept_at, i.received_at), i.id
        limit p_limit
        for update of i skip locked;
end $$;
