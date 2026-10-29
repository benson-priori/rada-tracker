-- billing feature gate: the two internal functions, their signatures, no grant, and the refusal.
select plan(9);

select tap.mk_tenant('Gate A') as a \gset

select has_function('billing', 'feature_enabled', array['uuid', 'text'], 'feature_enabled(tenant, feature) exists');
select has_function('billing', 'require_feature', array['uuid', 'text'], 'require_feature(tenant, feature) exists');
select isnt_definer('billing', 'feature_enabled', array['uuid', 'text'], 'feature_enabled reads under the caller''s context');
select isnt_definer('billing', 'require_feature', array['uuid', 'text'], 'and so does require_feature');
select is((select count(*)::integer from information_schema.role_routine_grants
           where routine_schema = 'billing' and routine_name in ('feature_enabled', 'require_feature')
             and grantee in ('rada_api', 'rada_worker', 'rada_listener', 'PUBLIC')),
          0, 'no process role may call them');

select ok(billing.feature_enabled(:'a', 'reports'), 'every feature is on until the billing tables exist');
select lives_ok(format('select billing.require_feature(%L, %L)', :'a', 'reports'), 'so the gate passes');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select false $$;
select tap.throws_hint(format('select billing.require_feature(%L, %L)', :'a', 'reports'), 'RD403', 'feature_off',
                       'a feature the package lacks is refused with feature_off');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select null::boolean $$;
select tap.throws_hint(format('select billing.require_feature(%L, %L)', :'a', 'reports'), 'RD403', 'feature_off',
                       'a null answer is refused too: the gate fails closed');
