-- identity.push_destination: the phone a push to a user goes to now (internal).
-- Callers: alerts.notify_members, when it decides whether to queue a push row beside the SMS, and
-- alerts.notification_claim_batch, when it sends one, so the two apply one rule.
-- Parameters: p_user.
-- Returns at most one row: the newest live token (set_at, then device id) of the user's active devices that still
-- hold a live mobile session of the user, one neither revoked nor past its absolute expiry. No row: no push.
-- Invariants: the token follows the phone's session, not the path that ended it. Sign-out, signing out
-- everywhere, a reused refresh token, a PIN lockout, a disabled user, the last membership removed and plain
-- expiry all end the session, and the stored token goes unused from that moment without any of them touching it.
-- A new sign-in on that phone makes it live again.
create or replace function identity.push_destination(p_user uuid)
returns table(token text, device_id uuid)
language sql stable
set search_path = pg_catalog
as $$
    select t.token, t.device_id
    from identity.push_tokens t join identity.devices d on d.id = t.device_id
    where d.user_id = p_user and d.status = 'active' and t.disabled_at is null
      and exists (select 1 from identity.sessions s
                  where s.device_id = d.id and s.user_id = p_user and s.kind = 'mobile'
                    and s.revoked_at is null and s.absolute_expires_at > now())
    order by t.set_at desc, t.device_id
    limit 1
$$;
