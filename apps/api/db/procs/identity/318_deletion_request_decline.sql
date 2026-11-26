-- identity.deletion_request_decline: staff decline an open account deletion request with a reason the person can be
-- told; the account stays as it is and the person may sign in again.
-- Callers: rada_api (staff with customers_edit).
-- Parameters: p_actor (staff), p_request (the request), p_reason (required; trimmed, 1..200 characters).
-- Raises: RD403 from identity.assert_staff; RD400 reason_invalid; RD404 deletion_request_not_found;
-- RD409 deletion_request_state (not open).
-- Invariants: decided by p_actor; audited identity.deletion_declined.
create or replace function identity.deletion_request_decline(p_actor uuid, p_request uuid, p_reason text)
returns table(id uuid, status text, decided_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
#variable_conflict use_column
declare
    v_reason text := nullif(btrim(p_reason), '');
    v_status text;
begin
    perform identity.assert_staff(p_actor, 'customers_edit');
    if v_reason is null or length(v_reason) > 200 then
        raise exception 'a reason of 1..200 characters is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select r.status into v_status from identity.deletion_requests r where r.id = p_request for update;
    if not found then
        raise exception 'no such deletion request' using errcode = 'RD404', hint = 'deletion_request_not_found';
    end if;
    if v_status <> 'open' then
        raise exception 'the deletion request is %', v_status using errcode = 'RD409', hint = 'deletion_request_state';
    end if;
    update identity.deletion_requests r
    set status = 'declined', decided_at = now(), decided_by = p_actor, decline_reason = v_reason
    where r.id = p_request;
    perform audit.record(p_actor, null, 'identity.deletion_declined', jsonb_build_object('request_id', p_request));
    return query select r.id, r.status, r.decided_at from identity.deletion_requests r where r.id = p_request;
end
$$;
