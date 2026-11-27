-- identity.deletion_request_open: an owner app or Fundi user asks for their account to be deleted; staff complete it
-- within 30 days. The same transaction signs them out everywhere: every live session (the calling one too) is
-- revoked with its step-up grants, and the push tokens of all their phones are deleted.
-- Callers: rada_api (POST /me/deletion-request, after a current step-up).
-- Parameters: p_actor (the caller), p_reason (optional; trimmed, blank means none, at most 200 characters).
-- Raises: RD400 reason_invalid; RD403 not_mobile_user (staff accounts are not deleted from an app).
-- Invariants: one open request per person; a repeat while one is open returns it with created = false and signs out
-- again; audited identity.deletion_requested only when created.
create or replace function identity.deletion_request_open(p_actor uuid, p_reason text)
returns table(id uuid, status text, reason text, requested_at timestamptz, due_by timestamptz, created boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
#variable_conflict use_column
declare
    v_reason text := nullif(btrim(p_reason), '');
    v_id uuid;
    v_sessions integer;
    v_tokens integer;
begin
    if length(v_reason) > 200 then
        raise exception 'reason longer than 200 characters' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    perform 1 from identity.users u where u.id = p_actor and identity.holds_kind(u.id, array['owner_user', 'technician']) for update;
    if not found then
        raise exception 'not an app user' using errcode = 'RD403', hint = 'not_mobile_user';
    end if;
    insert into identity.deletion_requests as r (user_id, reason, requested_at, due_by)
    values (p_actor, v_reason, now(), now() + interval '30 days')
    on conflict (user_id) where status = 'open' do nothing
    returning r.id into v_id;
    created := v_id is not null;
    v_sessions := identity.revoke_sessions_of(p_actor, null);
    with gone as (
        delete from identity.push_tokens t using identity.devices d
        where d.id = t.device_id and d.user_id = p_actor
        returning 1
    )
    select count(*) into v_tokens from gone;
    if created then
        perform audit.record(p_actor, null, 'identity.deletion_requested',
                             jsonb_build_object('request_id', v_id, 'sessions_ended', v_sessions,
                                                'push_tokens_removed', v_tokens));
    end if;
    return query
    select r.id, r.status, r.reason, r.requested_at, r.due_by, created
    from identity.deletion_requests r
    where r.user_id = p_actor and r.status = 'open';
end
$$;
