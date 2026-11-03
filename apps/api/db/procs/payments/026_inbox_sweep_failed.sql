-- payments.inbox_sweep_failed: the sweeper could not judge a stuck inbox row this time, so the row goes to the back
-- of payments.inbox_stuck_list and the rows behind it are reached.
-- Callers: rada_worker (the stuck-inbox sweeper, for a row it listed whose judging raised or whose source has no
-- adapter; in a transaction that commits, or the set-aside is lost with it).
-- Parameters: p_inbox.
-- Raises: nothing. An unknown row, or one judged since it was listed, is left as it is.
-- Invariants: only swept_at of a row still `new` changes, to the moment of the call, so the rows set aside in one
-- pass keep the order they were set aside in. The raw bytes, source and received_at are evidence and are never
-- changed (block_inbox_rewrite refuses it anyway).
create or replace function payments.inbox_sweep_failed(p_inbox bigint)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    update payments.inbox i set swept_at = clock_timestamp() where i.id = p_inbox and i.status = 'new';
end $$;
