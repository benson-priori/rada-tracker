-- The payments feature on the money reads (billing spec section 8): list_for_day, hesabu and the tenant path of
-- unmatched_list are refused without it; the staff path of unmatched_list never is.
select plan(10);

select tap.mk_tenant('Gate P') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner_a', 'owner');

select lives_ok(format('select * from payments.hesabu(%L, %L, core.operating_day(now()))', :'owner_a', :'a'),
                'with every feature on, hesabu answers');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select p_feature <> 'payments' $$;
select tap.throws_hint(format('select * from payments.hesabu(%L, %L, core.operating_day(now()))', :'owner_a', :'a'),
                       'RD403', 'feature_off', 'without payments hesabu is refused');
select tap.throws_hint(format('select * from payments.list_for_day(%L, %L, core.operating_day(now()))', :'owner_a', :'a'),
                       'RD403', 'feature_off', 'so is the day''s money');
select tap.throws_hint(format('select * from payments.unmatched_list(%L, %L)', :'owner_a', :'a'),
                       'RD403', 'feature_off', 'and the tenant''s unmatched money');
select tap.throws_hint(format('select payments.hesabu_count(%L, %L, core.operating_day(now()))', :'owner_a', :'a'),
                       'RD403', 'feature_off', 'and each count');
select tap.throws_hint(format('select payments.unmatched_count(%L, %L)', :'owner_a', :'a'),
                       'RD403', 'feature_off', 'of that money');
select lives_ok(format('select payments.unmatched_count(%L)', :'finance'), 'while staff still count every unmatched payment');
select lives_ok(format('select * from payments.unmatched_list(%L)', :'finance'),
                'staff still see every unmatched payment');
select tap.mk_user('owner_user') as stranger \gset
select tap.throws_hint(format('select * from payments.hesabu(%L, %L, core.operating_day(now()))', :'stranger', :'a'),
                       'RD403', 'not_a_member', 'membership is checked before the package, so a stranger learns nothing of it');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select true $$;
select lives_ok(format('select * from payments.list_for_day(%L, %L, core.operating_day(now()))', :'owner_a', :'a'),
                'with payments back on, the day''s money answers again');
