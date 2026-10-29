-- For db/policies/billing.sql, beside the adapters' receipts and allocations policies, which take this form at the
-- paste. Row level security for billing: an account and everything billed to it belong to its tenant. A request
-- with no tenant (a rule change, a held receipt) is visible only under bypass, the staff and worker path. The
-- settings in each policy are read once per statement (an InitPlan), not once per row.
-- billing.features, packages, package_terms, package_features, settings, approval_actions, approval_rules and
-- approval_votes carry no tenant column: they are platform tables, reached only through procedures that assert a
-- staff permission or run as the worker, and no process role holds a table privilege on them.
drop policy if exists tenant_rows on billing.accounts;
create policy tenant_rows on billing.accounts as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.account_errors;
create policy tenant_rows on billing.account_errors as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.periods;
create policy tenant_rows on billing.periods as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.subscriptions;
create policy tenant_rows on billing.subscriptions as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.tenant_prices;
create policy tenant_rows on billing.tenant_prices as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.invoices;
create policy tenant_rows on billing.invoices as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.invoice_lines;
create policy tenant_rows on billing.invoice_lines as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.credit_notes;
create policy tenant_rows on billing.credit_notes as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.approvals;
create policy tenant_rows on billing.approvals as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

-- For db/policies/billing.sql. Receipts and allocations are tenant-owned. A receipt with no tenant (held, or
-- reversed while held) is visible only under bypass, which is the staff and worker path, as for payments. The
-- settings in each policy are read once per statement (an InitPlan), not once per row.
-- core.collection_shortcodes, billing.intake_errors, billing.refunds and billing.reconciliations carry no tenant
-- column: they are platform tables, reached only through procedures that assert a staff permission or run as the
-- worker, and no process role holds a table privilege on them.
drop policy if exists tenant_rows on billing.receipts;
create policy tenant_rows on billing.receipts as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

drop policy if exists tenant_rows on billing.allocations;
create policy tenant_rows on billing.allocations as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
