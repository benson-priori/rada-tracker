-- alerts.delivery_report_record: keep what the provider says became of a message, and name the notification it is
-- about.
-- Callers: rada_api, from the provider's delivery-report webhook, after verify_origin (the path secret) and the body
-- cap.
-- Parameters: p_provider (the gateway's name), p_provider_ref (its id for the message, in the adapters' grammar),
-- p_state (delivered, failed, unknown), p_failure_reason (null, or a code from the adapters' closed vocabulary, only
-- with failed).
-- Returns: result (recorded: a new report or a state that moved; repeat: the state held, again; ignored: a state that
-- cannot replace the one held) and notification_id (the notification holding the ref, or null: an OTP's report, or
-- one that arrived before its mark). The id is for the log, never for the response to the provider.
-- Raises: RD400 report_invalid.
-- Invariants:
--  1. delivered is final; failed may become delivered (a delivery is proof, a failure only its absence); unknown
--     replaces neither. A repeat keeps the first failure reason.
--  2. A report never changes a notification: sent stays sent and nothing is resent, because the provider has already
--     retried delivery and a resend on a wrong report would deliver twice. A forged report can at most set a
--     delivery state.
--  3. Order-independent: the report is kept by (provider, provider_ref) whether or not a notification holds the ref
--     yet, and the notification finds it by the same key whenever its mark lands. Every call counts the report and
--     stamps last_at, so the provider's callback retries show.
create or replace function alerts.delivery_report_record(p_provider text, p_provider_ref text, p_state text,
                                                         p_failure_reason text default null)
returns table(result text, notification_id bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_held alerts.delivery_reports;
    v_result text;
begin
    if p_provider is null or p_provider !~ '^[a-z][a-z0-9_]{0,31}$'
       or p_provider_ref is null or p_provider_ref !~ '^[A-Za-z0-9_.:-]{1,100}$'
       or p_state is null or p_state not in ('delivered', 'failed', 'unknown')
       or (p_failure_reason is not null
           and (p_state <> 'failed' or p_failure_reason !~ '^[a-z][a-z0-9_]{0,63}$')) then
        raise exception 'a report is a provider, its message id, delivered, failed or unknown, and a reason code only with failed'
            using errcode = 'RD400', hint = 'report_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    insert into alerts.delivery_reports as d (provider, provider_ref, state, failure_reason)
    values (p_provider, p_provider_ref, p_state, p_failure_reason)
    on conflict on constraint delivery_reports_pkey do nothing;
    if found then
        v_result := 'recorded';
    else
        select * into v_held from alerts.delivery_reports d
        where d.provider = p_provider and d.provider_ref = p_provider_ref
        for update;
        v_result := case when v_held.state = p_state then 'repeat'
                         when v_held.state = 'delivered' or p_state = 'unknown' then 'ignored'
                         else 'recorded' end;
        update alerts.delivery_reports d
        set state = case when v_result = 'recorded' then p_state else d.state end,
            failure_reason = case when v_result = 'recorded' then p_failure_reason else d.failure_reason end,
            state_at = case when v_result = 'recorded' then now() else d.state_at end,
            last_at = now(),
            reports = d.reports + 1
        where d.provider = p_provider and d.provider_ref = p_provider_ref;
    end if;
    return query
        select v_result, (select n.id from alerts.notifications n
                          where n.provider = p_provider and n.provider_ref = p_provider_ref);
end $$;
