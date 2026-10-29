-- billing.package_upsert: staff create a package, or change one's name, display order and whether it is offered.
-- Callers: rada_api (staff with packages_edit).
-- Parameters: p_actor, p_code (^[a-z][a-z0-9_]{1,30}$, fixed once created), p_name (1..60 characters, no control
-- or bidi characters), p_rank (1..99, unique, fixed once created: an update states the rank it read), p_sort_order
-- (1..999, the display order), p_active, p_version (null creates; otherwise the version read).
-- Raises: RD403 from identity.assert_staff, billing_immutable (a different rank on update, from the table's guard);
-- RD400 code_invalid, name_invalid, rank_invalid, sort_order_invalid, active_invalid; RD404 package_not_found (a
-- version for a code that does not exist); RD409 version_conflict (a stale version, or a create for a code that
-- exists), rank_in_use, package_required (deactivating basic or standard).
-- Invariants:
--  1. A package is never deleted, so a code once used always names the same package; its terms and features are
--     separate writes (package_terms_set, package_feature_set).
--  2. A full update under the row lock and the version: every field is stated, none is kept by omission.
--  3. The rank says what is an upgrade, so it is unique by constraint (a race on it is rank_in_use, never a bare
--     unique violation) and fixed by billing.package_guard (SEC-41): reordering the panel is sort_order's job.
--  4. Audited with the old and the new values. Returns the package as packages_list shows it.
create or replace function billing.package_upsert(p_actor uuid, p_code text, p_name text, p_rank integer,
                                                  p_sort_order integer, p_active boolean,
                                                  p_version integer default null)
returns billing.package_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_old billing.packages;
    v_constraint text;
begin
    perform identity.assert_staff(p_actor, 'packages_edit');
    if p_code is null or p_code !~ '^[a-z][a-z0-9_]{1,30}$' then
        raise exception 'a package code is a lower-case letter then 1 to 30 of [a-z0-9_]'
            using errcode = 'RD400', hint = 'code_invalid';
    end if;
    if not coalesce(billing.text_ok(p_name, 60), false) then
        raise exception 'a package name is 1 to 60 characters' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    if p_rank is null or p_rank not between 1 and 99 then
        raise exception 'the rank is 1..99' using errcode = 'RD400', hint = 'rank_invalid';
    end if;
    if p_sort_order is null or p_sort_order not between 1 and 999 then
        raise exception 'the display order is 1..999' using errcode = 'RD400', hint = 'sort_order_invalid';
    end if;
    if p_active is null then
        raise exception 'active is always stated' using errcode = 'RD400', hint = 'active_invalid';
    end if;
    if not p_active and p_code in ('basic', 'standard') then
        raise exception 'basic and standard are always offered' using errcode = 'RD409', hint = 'package_required';
    end if;

    if p_version is null then
        begin
            insert into billing.packages(code, name, rank, sort_order, active)
            values (p_code, p_name, p_rank, p_sort_order, p_active);
        exception when unique_violation then
            get stacked diagnostics v_constraint = constraint_name;
            if v_constraint = 'packages_rank_key' then
                raise exception 'another package has rank %', p_rank using errcode = 'RD409', hint = 'rank_in_use';
            end if;
            raise exception 'package % exists', p_code using errcode = 'RD409', hint = 'version_conflict';
        end;
    else
        select * into v_old from billing.packages p where p.code = p_code for update;
        if not found then
            raise exception 'no package %', p_code using errcode = 'RD404', hint = 'package_not_found';
        end if;
        if v_old.version <> p_version then
            raise exception 'the package changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
        end if;
        update billing.packages p
        set name = p_name, rank = p_rank, sort_order = p_sort_order, active = p_active, version = p.version + 1
        where p.code = p_code;
    end if;

    perform audit.record(p_actor, null, 'billing.package_upsert', jsonb_build_object(
        'code', p_code,
        'old', case when v_old.code is not null
                    then jsonb_build_object('name', v_old.name, 'rank', v_old.rank, 'sort_order', v_old.sort_order,
                                            'active', v_old.active) end,
        'new', jsonb_build_object('name', p_name, 'rank', p_rank, 'sort_order', p_sort_order, 'active', p_active)));
    return billing.package_row(p_code);
end $$;
