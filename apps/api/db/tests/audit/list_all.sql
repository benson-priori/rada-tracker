-- audit.list_all: only a staff role holding audit_view_all reads it; tenant, actor and action filters narrow it,
-- the action prefix is literal (no pattern widens it), the id cursor pages without repeats, bad filters are
-- refused, and every answered call leaves one audit.viewed row after its own page.
select plan(19);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('staff', 'super') as gone \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
update identity.users set status = 'disabled' where id = :'gone';
select set_config('app.bypass_rls', 'on', true);
select audit.record(:'owner_a', :'a', 'payments.assigned', '{}');
select audit.record(:'owner_a', :'a', 'payments.cash_handin_set', '{}');
select audit.record(:'owner_a', :'a', 'paymentsx.other', '{}');
select audit.record(:'owner_b', :'b', 'payments.assigned', '{}');
select audit.record(:'super', null, 'identity.staff_created', '{}');
select max(id) as top from audit.log \gset

create function pg_temp.seen(p_tenant uuid, p_who uuid, p_what text, p_before bigint, p_limit integer) returns text
language sql as $$
    select string_agg(l.what || '@' || coalesce(l.tenant::text, '-'), ' ' order by l.id desc)
    from audit.list_all(current_setting('tap.super')::uuid, p_tenant, p_who, p_what, p_before, p_limit) l
    where l.id <= current_setting('tap.top')::bigint
$$;
select set_config('tap.super', :'super', true);
select set_config('tap.top', :'top', true);

select is((select count(*)::integer from audit.list_all(:'super', null, null, null, :'top' + 1, 500)
           where id <= :'top'), (select count(*)::integer from audit.log where id <= :'top'),
          'a super with no filter reads every tenant and the platform''s own rows');
select is(pg_temp.seen(:'a', null, null, :'top' + 1, 500),
          'paymentsx.other@' || :'a' || ' payments.cash_handin_set@' || :'a' || ' payments.assigned@' || :'a',
          'the tenant filter keeps one fleet, newest first');
select is(pg_temp.seen(null, :'owner_b', null, :'top' + 1, 500), 'payments.assigned@' || :'b',
          'the actor filter keeps one person');
select is(pg_temp.seen(null, null, 'payments.assigned', :'top' + 1, 500),
          'payments.assigned@' || :'b' || ' payments.assigned@' || :'a',
          'an action without a trailing dot is exact');
select is(pg_temp.seen(:'a', null, 'payments.', :'top' + 1, 500),
          'payments.cash_handin_set@' || :'a' || ' payments.assigned@' || :'a',
          'a trailing dot is a prefix that stops at the dot, so paymentsx is not matched');
select is(pg_temp.seen(:'a', null, 'payments', :'top' + 1, 500), null,
          'without the dot nothing is a prefix match');

select is((select string_agg(what, ' ' order by id desc)
           from audit.list_all(:'super', :'a', null, null, :'top' + 1, 2)),
          'paymentsx.other payments.cash_handin_set', 'the limit cuts the first page');
select is((select string_agg(what, ' ' order by id desc)
           from audit.list_all(:'super', :'a', null, null,
                               (select min(id) from audit.list_all(:'super', :'a', null, null, :'top' + 1, 2)), 2)),
          'payments.assigned', 'the cursor continues below the last id without a repeat');

select tap.throws_hint(format('select * from audit.list_all(%L, null, null, %L, null, 10)', :'super', 'payments.%'),
                       'RD400', 'filter_invalid', 'a pattern character in the action is refused, not matched');
select tap.throws_hint(format('select * from audit.list_all(%L, null, null, %L, null, 10)', :'super', ''),
                       'RD400', 'filter_invalid', 'an empty action is refused');
select tap.throws_hint(format('select * from audit.list_all(%L, null, null, %L, null, 10)', :'super', repeat('a', 65)),
                       'RD400', 'filter_invalid', 'an action over 64 chars is refused');
select tap.throws_hint(format('select * from audit.list_all(%L, null, null, null, null, 0)', :'super'),
                       'RD400', 'filter_invalid', 'a limit of 0 is refused');
select tap.throws_hint(format('select * from audit.list_all(%L, null, null, null, null, 501)', :'super'),
                       'RD400', 'filter_invalid', 'a limit over 500 is refused');

select tap.throws_hint(format('select * from audit.list_all(%L, null, null, null, null, 10)', :'support'),
                       'RD403', 'permission_denied', 'a staff role without audit_view_all is refused');
select tap.throws_hint(format('select * from audit.list_all(%L, %L, null, null, null, 10)', :'owner_a', :'a'),
                       'RD403', 'not_staff', 'a fleet owner is refused, even for their own fleet');
select tap.throws_hint(format('select * from audit.list_all(%L, null, null, null, null, 10)', :'gone'),
                       'RD403', 'actor_disabled', 'a disabled super is refused');
select tap.throws_hint(format('select * from audit.list_all(%L, null, null, null, null, 10)', gen_random_uuid()),
                       'RD403', 'actor_unknown', 'an unknown actor is refused');

select max(id) as before_read from audit.log \gset
select count(*) from audit.list_all(:'super', :'a', null, 'payments.', null, 500);
select is((select meta - 'before' from audit.log where id > :'before_read' and what = 'audit.viewed'),
          jsonb_build_object('tenant', :'a'::uuid, 'who', null, 'what', 'payments.', 'limit', 500, 'rows', 2),
          'one audit.viewed row per answered call, naming the filters and the rows returned');
select is((select tenant from audit.log where id > :'before_read' and what = 'audit.viewed'), :'a'::uuid,
          'and it carries the tenant read, so the fleet''s own audit view shows it');
