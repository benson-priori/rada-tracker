-- billing.approver_count: how many people could decide a request that needs a permission.
-- Callers: billing.movement_open, billing.approval_rule_set, billing.approval_rule_apply.
-- Parameters: p_permission; p_except (the requester, who never decides their own request; null for nobody).
-- Raises: nothing.
-- Invariants: the staff identity.staff_trusted counts as people (active, holding the permission, 72 hours past their
-- last reset, never the bootstrap actor). Read-only. plpgsql because it calls identity (REVIEW.md: a fresh build
-- creates billing first).
create or replace function billing.approver_count(p_permission text, p_except uuid)
returns integer
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return (select count(*)::integer
            from identity.users u
            where identity.holds_kind(u.id, array['staff']) and u.id is distinct from p_except
              and identity.staff_trusted(u.id, p_permission));
end $$;
