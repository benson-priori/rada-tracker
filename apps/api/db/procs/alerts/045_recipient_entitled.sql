-- alerts.recipient_entitled: whether a member should hear a notice about a vehicle (internal).
-- Callers: alerts.notify_members, when it chooses the recipients, and alerts.notification_claim_batch, when it
-- sends to them, so the two apply one rule and a member who lost the plate or the permission while a row waited is
-- not sent it.
-- Parameters: p_role and p_scope (the membership), p_permission (the tenant permission the notice needs), p_plate
-- (the vehicle's plate, null for a fleet-wide notice).
-- Invariants: the role must hold the permission, and the scope must cover the plate. A null scope covers
-- everything; a fleet-wide notice reaches unscoped members only.
create or replace function alerts.recipient_entitled(p_role text, p_scope text[], p_permission text, p_plate text)
returns boolean
language sql stable
set search_path = pg_catalog
as $$
    select exists (select 1 from identity.permission_matrix pm
                   where pm.kind = 'owner_user' and pm.role = p_role and pm.perm = p_permission)
       and (p_scope is null or (p_plate is not null and p_plate = any(p_scope)))
$$;
