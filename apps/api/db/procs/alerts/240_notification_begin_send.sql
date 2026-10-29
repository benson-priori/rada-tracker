-- alerts.notification_begin_send: the worker is about to hand a claimed notification to the provider.
-- Callers: rada_worker, between the claim and the send.
-- Parameters: p_id, p_claim (the claim_token the claim returned with the row).
-- Raises: RD404 notification_not_found; RD409 notification_state when the caller does not hold a live claim.
-- Invariants: this is the fence between "provably not sent" and "may have been sent". Before it, a lapsed claim
-- is requeued; after it, a lapsed claim becomes unknown and is never resent. It is decided under the row lock, so
-- it holds however slow the worker is. The fence keys on the claim's token, not on the worker's name, so a worker
-- whose claim was taken back and claimed again, even under the same name, cannot pass it a second time. A claim
-- whose lease has run out is no longer held, so the worker skips the row instead of sending it. Repeating the
-- call with the same token keeps the first send_started_at.
drop function if exists alerts.notification_begin_send(bigint, text);
create or replace function alerts.notification_begin_send(p_id bigint, p_claim bigint) returns void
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
    if v_n.status <> 'claimed' or not coalesce(v_n.claim_seq = p_claim, false)
       or (v_n.send_started_at is null and v_n.lease_until <= now()) then
        raise exception 'this claim does not hold the notification' using errcode = 'RD409',
            hint = 'notification_state';
    end if;
    if v_n.send_started_at is null then
        update alerts.notifications n set send_started_at = now(), updated_at = now() where n.id = p_id;
    end if;
end $$;
