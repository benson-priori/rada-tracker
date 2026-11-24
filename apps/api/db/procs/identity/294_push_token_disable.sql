-- identity.push_token_disable: stop using a token Expo reported as no longer registered.
-- Callers: rada_worker (machine path: the push ticket or receipt is the record, no audit row).
-- Parameters: p_token, p_reason (a stable snake_case code such as device_not_registered).
-- Raises: RD400 reason_invalid.
-- Invariants: returns whether a live token was disabled; repeating it is a no-op; setting the token again from the
-- app makes it live again.
create or replace function identity.push_token_disable(p_token text, p_reason text)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    if p_reason is null or p_reason !~ '^[a-z][a-z0-9_]{0,63}$' then
        raise exception 'reason invalid' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    update identity.push_tokens t set disabled_at = now(), disabled_reason = p_reason
    where t.token = p_token and t.disabled_at is null;

    return found;
end $$;
