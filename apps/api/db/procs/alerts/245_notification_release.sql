-- alerts.notification_release: hand back a claimed notification the worker has not begun to send.
-- Callers: rada_worker, for rows it claimed and will not send, such as at shutdown.
-- Parameters: p_id, p_claim (the claim_token the claim returned with the row).
-- Raises: RD404 notification_not_found; RD409 notification_state when the caller's claim does not hold the row or
-- the send has begun.
-- Invariants:
--  1. Before begin_send nothing was sent, so the row is queued again at once, as the sweep would queue it once the
--     lease ran out. It keeps its not_before, and so its place in the queue. No attempt is counted, no error is
--     recorded, and the slot of the tenant's daily cap it took stays with it, so the next claim takes no second one.
--  2. After begin_send the message may have reached the provider, so that claim is marked, never released.
--  3. A claim whose lease has run out may still release the row: no other claim can take it until the sweep
--     requeues it, and both leave the row the same.
--  4. Repeating the call with the same token while the row is queued changes nothing, so a release retried after a
--     lost connection is safe. The token stays on the row until the next claim replaces it.
create or replace function alerts.notification_release(p_id bigint, p_claim bigint) returns void
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_n alerts.notifications;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_n from alerts.notifications n where n.id = p_id for update;
    if v_n.id is null then
        raise exception 'no such notification' using errcode = 'RD404', hint = 'notification_not_found';
    end if;
    if not coalesce(v_n.claim_seq = p_claim, false) or v_n.status not in ('claimed', 'queued')
       or v_n.send_started_at is not null then
        raise exception 'this claim does not hold the notification unsent' using errcode = 'RD409',
            hint = 'notification_state';
    end if;
    if v_n.status = 'claimed' then
        update alerts.notifications n
        set status = 'queued', lease_until = null, last_outcome = null, updated_at = now()
        where n.id = p_id;
    end if;
end $$;
