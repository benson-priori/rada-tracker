-- billing.package_feature_set: staff switch one feature key on or off for a package.
-- Callers: rada_api (staff with packages_edit).
-- Parameters: p_actor, p_code, p_feature (a key of billing.features), p_on.
-- Raises: RD403 from identity.assert_staff; RD400 active_invalid (p_on null), feature_unknown; RD404
-- package_not_found.
-- Invariants: an addition applies at once and a removal from each period that starts after it (B4), because
-- billing.feature_enabled reads both a period's frozen keys and its package's keys now. Retry-safe: setting what is
-- already set changes nothing and is not audited again; a change is audited. One person, with an alert (the
-- user's decision): billing.job_invariants counts the audit (event billing.package_feature_set, meta keys code,
-- feature and on) in features_added_7d and features_added_1h, so the event name, the three keys and the
-- audit-only-a-change rule are part of its contract.
create or replace function billing.package_feature_set(p_actor uuid, p_code text, p_feature text, p_on boolean)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_changed integer;
begin
    perform identity.assert_staff(p_actor, 'packages_edit');
    if p_on is null then
        raise exception 'on or off is always stated' using errcode = 'RD400', hint = 'active_invalid';
    end if;
    if not exists (select 1 from billing.packages p where p.code = p_code) then
        raise exception 'no package %', p_code using errcode = 'RD404', hint = 'package_not_found';
    end if;
    if not exists (select 1 from billing.features f where f.key = p_feature) then
        raise exception 'unknown feature %', p_feature using errcode = 'RD400', hint = 'feature_unknown';
    end if;

    if p_on then
        insert into billing.package_features(package_code, feature) values (p_code, p_feature)
        on conflict do nothing;
    else
        delete from billing.package_features f where f.package_code = p_code and f.feature = p_feature;
    end if;
    get diagnostics v_changed = row_count;
    if v_changed > 0 then
        perform audit.record(p_actor, null, 'billing.package_feature_set', jsonb_build_object(
            'code', p_code, 'feature', p_feature, 'on', p_on));
    end if;
end $$;
