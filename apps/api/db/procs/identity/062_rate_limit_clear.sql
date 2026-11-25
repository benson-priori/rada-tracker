-- identity.rate_limit_clear: forget every hit of one rate-limit key, so a wait that no longer applies ends early
-- (a correct sign-in code ends the wait before the next code to that phone).
-- Callers: rada_api.
-- Parameters: p_key (as identity.rate_limit_hit takes it).
-- Raises: RD400 key_invalid.
-- Invariants: takes the key's advisory lock like rate_limit_hit; clearing a key with no hits is a no-op.
create or replace function identity.rate_limit_clear(p_key text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    if p_key is null or length(p_key) not between 1 and 200 then
        raise exception 'rate limit key must be 1..200 chars' using errcode = 'RD400', hint = 'key_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('rate_limit:' || p_key));
    delete from identity.rate_limit_hits h where h.key = p_key;
end $$;
