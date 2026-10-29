-- Row level security for payments. The payments, assignments and cash hand-ins are tenant-owned.
-- payments.inbox and payments.status_results are not: an inbox row arrives before anyone knows whose money it
-- is, and a row that resolves to no vehicle has no tenant at all, so there is nothing to key a policy on. They
-- carry no tenant column, are reachable only through procedures that assert a staff permission or run as the
-- worker, and no process role holds a table privilege on them.
-- A payment with no tenant (unmatched, wrong shortcode) is visible only under bypass, which is the staff path.
drop policy if exists tenant_rows on payments.payments;
create policy tenant_rows on payments.payments as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on payments.assignments;
create policy tenant_rows on payments.assignments as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on payments.cash_handins;
create policy tenant_rows on payments.cash_handins as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
