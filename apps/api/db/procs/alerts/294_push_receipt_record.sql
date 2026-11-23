-- alerts.push_receipt_record: keep what Expo's receipt says became of a push message, and stop pushing to a device
-- Expo no longer knows.
-- Callers: rada_worker (machine path: the receipt is the record, no audit row).
-- Parameters: p_ticket (Expo's ticket id, the row's provider_ref), p_state (delivered, failed, unknown),
-- p_failure_reason (null, or a code from the push adapter's closed vocabulary, only with failed).
-- Returns: result and notification_id as alerts.delivery_report_record, and token_disabled (whether this receipt
-- disabled the device's push token).
-- Raises: RD400 report_invalid.
-- Invariants:
--  1. The report is kept exactly as delivery_report_record keeps one for provider expo, so the same state rules hold.
--  2. device_not_registered disables the live token of the device the row went to, unless that token was set after
--     the message was sent: the app registered again since, so the receipt is about a token it no longer holds.
--  3. Nothing else changes a notification or a token; repeating a receipt is a no-op.
create or replace function alerts.push_receipt_record(p_ticket text, p_state text, p_failure_reason text default null)
returns table(result text, notification_id bigint, token_disabled boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_result text;
    v_id bigint;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select r.result, r.notification_id into v_result, v_id
    from alerts.delivery_report_record('expo', p_ticket, p_state, p_failure_reason) r;
    token_disabled := false;
    if v_id is not null and p_failure_reason = 'device_not_registered' then
        update identity.push_tokens t
        set disabled_at = now(), disabled_reason = 'device_not_registered'
        from alerts.notifications n
        where n.id = v_id and n.channel = 'push' and t.device_id = n.push_device_id
          and t.disabled_at is null and t.set_at <= n.sent_at;
        token_disabled := found;
    end if;
    result := v_result;
    notification_id := v_id;
    return next;
end $$;
