-- identity.rate_limit_hit: exact sliding-window rate limit over identity.rate_limit_hits, one key per call.
-- Callers: rada_api, rada_worker, procedures (otp_issue, stepup_code_issue, phone_change_begin).
-- Parameters: p_key (opaque, 1..200 chars; the app hashes phones and emails before building keys),
-- p_window_seconds (1..86400), p_limit (1..100000).
-- Raises: RD400 key_invalid, RD400 window_invalid.
-- Invariants: a transaction-scoped advisory lock on the key makes check-and-count atomic, so concurrent calls can
-- never admit more than p_limit hits per window; hits at or before the window edge are deleted on every call so
-- the table stays bounded by the live windows; retry_after is whole seconds until the oldest hit leaves the window.
create or replace function identity.rate_limit_hit(p_key text, p_window_seconds integer, p_limit integer)
returns table(allowed boolean, count integer, retry_after integer)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_cutoff timestamptz;
    v_count integer;
    v_oldest timestamptz;
begin
    if p_key is null or length(p_key) not between 1 and 200 then
        raise exception 'rate limit key must be 1..200 chars' using errcode = 'RD400', hint = 'key_invalid';
    end if;
    if p_window_seconds is null or p_window_seconds not between 1 and 86400
       or p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'window 1..86400 s and limit 1..100000' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('rate_limit:' || p_key));
    v_cutoff := now() - make_interval(secs => p_window_seconds);
    delete from identity.rate_limit_hits h where h.key = p_key and h.at <= v_cutoff;
    select count(*), min(h.at) into v_count, v_oldest from identity.rate_limit_hits h where h.key = p_key;
    if v_count >= p_limit then
        return query select false, v_count, greatest(1, floor(extract(epoch from (v_oldest - v_cutoff)))::integer + 1);
        return;
    end if;
    insert into identity.rate_limit_hits(key, at) values (p_key, now());
    return query select true, v_count + 1, 0;
end $$;
