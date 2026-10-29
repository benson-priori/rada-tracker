-- billing.feature_enabled: whether a tenant's package gives it a feature right now (internal).
-- Callers: billing.require_feature, and procedures that shape a result by the package rather than refuse.
-- Parameters: p_tenant, p_feature (a key of billing.features).
-- Returns: Basic's keys while the account is paused or the period holding now is a skip. With no account yet, in
-- the trial, or before the first period is decided: the newest choice's keys now, otherwise Standard's. Otherwise the
-- keys the newest decided period that is not a skip froze at its start, plus its package's keys now, so an added key
-- applies at once and a removed one from the next period, and the gap before the next period is decided keeps the
-- last one's. Never null.
-- Raises: RD400 feature_unknown (the key is not in billing.features).
-- Invariants: never called on a path that records what the platform observes (ingest, the trip engine, the
-- matcher, the inbox, notices, prunes). Not security definer: it reads under the calling procedure's context.
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_paused boolean;
    v_now record;
    v_last record;
    v_package text;
begin
    if not exists (select 1 from billing.features f where f.key = p_feature) then
        raise exception 'no such feature' using errcode = 'RD400', hint = 'feature_unknown';
    end if;
    select a.restricted_since is not null into v_paused from billing.accounts a where a.tenant_id = p_tenant;
    select x.kind into v_now from billing.period_at(p_tenant, now()) x;
    select p.kind, p.package_code, p.features into v_last
    from billing.periods p
    where p.tenant_id = p_tenant and p.kind <> 'skipped' and p.starts_on <= billing.day_of(now())
    order by p.starts_on desc
    limit 1;

    if v_paused or v_now.kind = 'skipped' then
        v_package := 'basic';
    elsif v_last.kind is distinct from 'billable' then
        v_package := coalesce(billing.subscription_at(p_tenant, now()), 'standard');
    else
        return p_feature = any(v_last.features)
               or exists (select 1 from billing.package_features f
                          where f.package_code = v_last.package_code and f.feature = p_feature);
    end if;
    return exists (select 1 from billing.package_features f where f.package_code = v_package and f.feature = p_feature);
end $$;
