-- alerts.check_notice: the validation every path that queues a notification shares.
-- Internal: alerts.notify_members, alerts.notification_enqueue.
-- Raises: RD400 template_invalid, params_invalid, dedupe_key_invalid, severity_invalid, expiry_invalid.
-- Invariants: the params are an object under 4 KiB with no phone number in it, because a notification never holds
-- a destination; the expiry is 5 minutes to 7 days, so every queued row leaves the queue on its own.
create or replace function alerts.check_notice(p_template text, p_params jsonb, p_dedupe_key text, p_severity text,
                                               p_expires_in interval)
returns void
language plpgsql immutable
set search_path = pg_catalog
as $$
begin
    if p_template is null or p_template !~ '^[a-z_.]{1,40}$' then
        raise exception 'template is 1 to 40 characters of [a-z_.]' using errcode = 'RD400', hint = 'template_invalid';
    end if;
    if p_params is null or jsonb_typeof(p_params) <> 'object' or octet_length(p_params::text) > 4096
       or alerts.phone_shaped(p_params::text) then
        raise exception 'params are an object under 4 KiB with no phone number' using errcode = 'RD400',
            hint = 'params_invalid';
    end if;
    if p_dedupe_key is null or length(p_dedupe_key) not between 1 and 200 then
        raise exception 'dedupe key is 1 to 200 characters' using errcode = 'RD400', hint = 'dedupe_key_invalid';
    end if;
    if p_severity is null or p_severity not in ('info', 'warning', 'critical') then
        raise exception 'severity is info, warning or critical' using errcode = 'RD400', hint = 'severity_invalid';
    end if;
    if p_expires_in is null or p_expires_in not between interval '5 minutes' and interval '7 days' then
        raise exception 'expiry is 5 minutes to 7 days' using errcode = 'RD400', hint = 'expiry_invalid';
    end if;
end $$;
