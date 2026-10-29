-- alerts.notification_mark: record what a send did and return the notification's new status.
-- Callers: rada_worker, after the send.
-- Parameters: p_id, p_claim (the claim_token the claim returned), p_outcome (sent, retry, failed, unknown, parked),
-- p_error (a snake_case code, never provider prose), p_retry_after (1..86400 seconds; retry waits 60 when null,
-- parked waits for a wake or expiry), p_provider and p_provider_ref (the gateway's name and its id for the message,
-- both or neither, only with sent; the adapters pass null when the provider gave no id in their grammar).
-- Raises: RD400 outcome_invalid, error_invalid, retry_after_invalid, provider_ref_invalid; RD404
-- notification_not_found; RD409 notification_state.
-- Invariants:
--  1. Only the claim holding the row marks it, named by its token. sent, retry, failed and unknown also require
--     begin_send, because they say a send was attempted; parked does not (a budget refusal comes before the
--     provider).
--  2. retry, failed, sent and unknown count an attempt; the fifth retry is failed. parked counts nothing.
--  3. Two exceptions keep a retried mark safe: the same claim repeating the outcome it last recorded gets the
--     current status back and changes nothing, and the claim the sweep turned unknown (claim_expired) may still
--     record the true outcome.
--  4. The ref is how alerts.delivery_report_record's reports find the notification. A ref another notification
--     already holds is a provider fault, not a reason to lose the send: the row is sent with no ref and last_error
--     provider_ref_taken. Two marks racing with one ref leave the second a unique violation (23505), and its retry
--     takes that path.
drop function if exists alerts.notification_mark(bigint, text, text, text, integer);
drop function if exists alerts.notification_mark(bigint, bigint, text, text, integer);
create or replace function alerts.notification_mark(p_id bigint, p_claim bigint, p_outcome text,
                                                    p_error text default null, p_retry_after integer default null,
                                                    p_provider text default null, p_provider_ref text default null)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_n alerts.notifications;
    v_late boolean;
    v_held boolean;
    v_status text;
    v_attempts integer;
    v_ref_taken boolean;
begin
    if p_outcome is null or p_outcome not in ('sent', 'retry', 'failed', 'unknown', 'parked') then
        raise exception 'outcome is sent, retry, failed, unknown or parked' using errcode = 'RD400',
            hint = 'outcome_invalid';
    end if;
    if p_error is not null and p_error !~ '^[a-z][a-z0-9_]{0,63}$' then
        raise exception 'error is a snake_case code' using errcode = 'RD400', hint = 'error_invalid';
    end if;
    if p_retry_after is not null and p_retry_after not between 1 and 86400 then
        raise exception 'retry_after is 1 to 86400 seconds' using errcode = 'RD400', hint = 'retry_after_invalid';
    end if;
    if (p_provider is null) <> (p_provider_ref is null)
       or (p_provider_ref is not null and (p_outcome <> 'sent' or p_provider !~ '^[a-z][a-z0-9_]{0,31}$'
                                           or p_provider_ref !~ '^[A-Za-z0-9_.:-]{1,100}$')) then
        raise exception 'provider and provider_ref come together, only with sent, in the adapters'' grammar'
            using errcode = 'RD400', hint = 'provider_ref_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_n from alerts.notifications n where n.id = p_id for update;
    if v_n.id is null then
        raise exception 'no such notification' using errcode = 'RD404', hint = 'notification_not_found';
    end if;
    v_held := coalesce(v_n.claim_seq = p_claim, false);
    if v_held and v_n.status <> 'claimed' and v_n.last_outcome is not distinct from p_outcome then
        return v_n.status;
    end if;
    v_late := v_n.status = 'unknown' and v_n.last_error = 'claim_expired';
    if not v_held or not (v_n.status = 'claimed' or v_late) then
        raise exception 'this claim does not hold the notification' using errcode = 'RD409',
            hint = 'notification_state';
    end if;
    if p_outcome <> 'parked' and v_n.send_started_at is null then
        raise exception 'begin_send comes before a send outcome' using errcode = 'RD409', hint = 'notification_state';
    end if;

    v_ref_taken := p_provider_ref is not null and exists (
        select 1 from alerts.notifications o
        where o.provider = p_provider and o.provider_ref = p_provider_ref and o.id <> p_id);
    v_attempts := v_n.attempts + case when p_outcome = 'parked' or v_late then 0 else 1 end;
    v_status := case p_outcome
                    when 'retry' then case when v_attempts >= 5 then 'failed' else 'queued' end
                    else p_outcome end;
    update alerts.notifications n
    set status = v_status,
        attempts = v_attempts,
        last_outcome = p_outcome,
        last_error = case when v_ref_taken then 'provider_ref_taken' else p_error end,
        provider = case when v_ref_taken then null else p_provider end,
        provider_ref = case when v_ref_taken then null else p_provider_ref end,
        not_before = case when v_status = 'queued' then now() + make_interval(secs => coalesce(p_retry_after, 60))
                          when v_status = 'parked' and p_retry_after is not null
                              then now() + make_interval(secs => p_retry_after)
                          when v_status = 'parked' then null
                          else n.not_before end,
        sent_at = case when v_status = 'sent' then now() else n.sent_at end,
        lease_until = null,
        send_started_at = case when v_status in ('queued', 'parked') then null else n.send_started_at end,
        updated_at = now()
    where n.id = p_id;
    return v_status;
end $$;
