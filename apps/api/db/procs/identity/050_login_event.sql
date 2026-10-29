-- identity.login_event: append one authentication event for anomaly detection (never a code, token or full phone).
-- Callers: procedures only (OTP, sessions, staff login, phone change).
-- Parameters: p_kind (identity.login_events.kind), p_outcome, p_user (null when unknown), p_phone (only its last
-- three digits are kept), p_ip, p_user_agent, p_meta.
-- Raises: nothing of its own.
-- Invariants: append-only by construction; pruned by identity.job_prune_login_events.
create or replace function identity.login_event(p_kind text, p_outcome text, p_user uuid, p_phone text, p_ip text,
                                                p_user_agent text, p_meta jsonb default '{}'::jsonb)
returns void
language sql volatile
security definer set search_path = pg_catalog, identity
as $$
    insert into identity.login_events(kind, outcome, user_id, phone_last3, ip, user_agent, meta)
    values (p_kind, p_outcome, p_user, right(p_phone, 3), left(p_ip, 64), left(p_user_agent, 512), coalesce(p_meta, '{}'::jsonb))
$$;
