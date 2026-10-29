-- identity.staff_trusted: true when a staff member counts as a person for a two-person rule: active staff holding
-- the permission, never the setup account, and 72 hours past identity.users.trusted_from (the account's creation, its
-- last role change or reactivation, or a password or TOTP set by someone else).
-- Callers: procedures only (billing.approver_count, billing.movement_open, billing.approval_decide, and the collection
-- shortcode asks and approvals).
-- Parameters: p_user, p_perm.
-- Raises: nothing; never null.
-- Invariants: read-only. The 72 hours are fixed here and are not a setting, because a staff-editable window would be
-- a lever one person could lower. plpgsql because billing calls it and a fresh build creates billing first
-- (REVIEW.md).
create or replace function identity.staff_trusted(p_user uuid, p_perm text)
returns boolean
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return coalesce(p_user <> identity.bootstrap_actor()
                    and identity.staff_has(p_user, p_perm)
                    and exists (select 1 from identity.users u
                                where u.id = p_user and u.trusted_from <= now() - interval '72 hours'), false);
end $$;
