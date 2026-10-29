-- billing.require_feature: refuse a member procedure when the tenant's package lacks a feature (internal).
-- Callers: member procedures, after tenancy.assert_member, for what a tenant sees or starts.
-- Parameters: p_tenant, p_feature (a key of billing.features).
-- Raises: RD403 feature_off.
-- Invariants: the one refusal for a gated feature; the rule itself is billing.feature_enabled. A null answer
-- refuses, so the gate fails closed whatever that body returns.
create or replace function billing.require_feature(p_tenant uuid, p_feature text)
returns void
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    if not coalesce(billing.feature_enabled(p_tenant, p_feature), false) then
        raise exception 'feature % is not in this tenant''s package', p_feature
            using errcode = 'RD403', hint = 'feature_off';
    end if;
end;
$$;
