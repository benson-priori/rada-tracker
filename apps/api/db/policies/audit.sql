-- Row level security for audit.log (column is "tenant"). Rows without a tenant are global (staff and machine
-- actions) and pass in every context; rows of another tenant never do. An insert with RETURNING is also checked
-- against the using clause, which is why global rows must pass it.
drop policy if exists tenant_rows on audit.log;
create policy tenant_rows on audit.log as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant is null
           or tenant = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant is null
           or tenant = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
