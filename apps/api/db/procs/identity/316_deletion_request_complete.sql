-- identity.deletion_request_complete: staff carry out an open account deletion request. The person's name, phone and
-- email are erased, the account is disabled, their memberships end, every session is revoked, their phones are
-- locked, their push tokens deleted and their PIN deleted. Trips and money records stay with the tenant.
-- Callers: rada_api (staff with customers_edit).
-- Parameters: p_actor (staff), p_request (the request).
-- Raises: RD403 from identity.assert_staff; RD404 deletion_request_not_found; RD409 deletion_request_state (not open);
-- RD409 sole_owner (the person is the active owner of a tenant that still has other active members).
-- Invariants: the request row stays as the record, completed by p_actor; audited identity.deletion_completed without
-- the erased details.
create or replace function identity.deletion_request_complete(p_actor uuid, p_request uuid)
returns table(id uuid, status text, decided_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
#variable_conflict use_column
declare
    v_user uuid;
    v_status text;
    v_memberships integer;
    v_sessions integer;
begin
    perform identity.assert_staff(p_actor, 'customers_edit');
    select r.user_id, r.status into v_user, v_status
    from identity.deletion_requests r where r.id = p_request for update;
    if not found then
        raise exception 'no such deletion request' using errcode = 'RD404', hint = 'deletion_request_not_found';
    end if;
    if v_status <> 'open' then
        raise exception 'the deletion request is %', v_status using errcode = 'RD409', hint = 'deletion_request_state';
    end if;
    perform 1 from identity.users u where u.id = v_user for update;
    if exists (select 1 from tenancy.memberships m
               where m.user_id = v_user and m.role = 'owner' and m.status = 'active'
                 and exists (select 1 from tenancy.memberships o
                             where o.tenant_id = m.tenant_id and o.user_id <> v_user and o.status = 'active')) then
        raise exception 'the person still owns a tenant with other members'
            using errcode = 'RD409', hint = 'sole_owner';
    end if;
    with ended as (
        update tenancy.memberships m set status = 'removed', updated_at = now()
        where m.user_id = v_user and m.status = 'active'
        returning 1
    )
    select count(*) into v_memberships from ended;
    v_sessions := identity.revoke_sessions_of(v_user, null);
    delete from identity.push_tokens t using identity.devices d where d.id = t.device_id and d.user_id = v_user;
    delete from identity.pins p where p.user_id = v_user;
    update identity.devices d set status = 'locked' where d.user_id = v_user and d.status <> 'locked';
    update identity.users u
    set name = null, phone = null, email = null, status = 'disabled', updated_at = now()
    where u.id = v_user;
    update identity.deletion_requests r
    set status = 'completed', decided_at = now(), decided_by = p_actor
    where r.id = p_request;
    perform audit.record(p_actor, null, 'identity.deletion_completed',
                         jsonb_build_object('request_id', p_request, 'user_id', v_user,
                                            'memberships_ended', v_memberships, 'sessions_ended', v_sessions));
    return query select r.id, r.status, r.decided_at from identity.deletion_requests r where r.id = p_request;
end
$$;
