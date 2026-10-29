-- Row level security for tenancy. A row is visible when the transaction bypasses RLS (machine, worker and staff
-- procedures set app.bypass_rls = on at entry) or when it belongs to the tenant in app.tenant_id (set by
-- tenancy.assert_member). Policies apply to rada_owner too (force row level security).
drop policy if exists tenant_rows on tenancy.memberships;
create policy tenant_rows on tenancy.memberships as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on tenancy.support_grants;
create policy tenant_rows on tenancy.support_grants as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on tenancy.invites;
create policy tenant_rows on tenancy.invites as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on tenancy.ownership_transfers;
create policy tenant_rows on tenancy.ownership_transfers as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

-- A targeted addition to db/policies/tenancy.sql: the tenant status history belongs to its tenant.
drop policy if exists tenant_rows on tenancy.tenant_status_log;
create policy tenant_rows on tenancy.tenant_status_log as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
