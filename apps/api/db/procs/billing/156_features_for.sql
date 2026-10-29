-- billing.features_for: the feature keys a tenant's package gives it now, so the app can hide what the procedures
-- would refuse anyway.
-- Callers: rada_api (members with fleet_view, support grants included).
-- Parameters: p_actor, p_tenant.
-- Raises: RD403 from tenancy.assert_member.
-- Invariants: read-only. Each key's answer is billing.feature_enabled, the rule every gate uses, so the app never
-- shows a feature the procedures refuse, nor hides one they allow. Sorted.
create or replace function billing.features_for(p_actor uuid, p_tenant uuid)
returns text[]
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return array(select f.key from billing.features f
                 where coalesce(billing.feature_enabled(p_tenant, f.key), false)
                 order by f.key);
end $$;
