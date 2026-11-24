-- alerts.preferences_get and alerts.preferences_set: every switchable kind on until turned off, a member reads and
-- changes only their own switches, every error code, the audit only on a change, and the three places a kind turned
-- off is honoured (notify_members, the claim and the list) while the alert still opens by its id. A money kind is
-- never switchable, the switches go with the membership, and the table is the procedures' alone.
select plan(24);

update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
select tap.mk_tenant('Prefs A') as a \gset
select tap.mk_tenant('Prefs B') as b \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as manager \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'manager', 'manager');
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDP 001A', null)).id as v1 \gset

create function pg_temp.switches(p_actor uuid, p_tenant uuid) returns text
language sql as $$
    select string_agg(s.kind || '=' || s.enabled, ',') from alerts.preferences_get(p_actor, p_tenant) s
$$;
grant execute on function pg_temp.switches(uuid, uuid) to rada_api;

set role rada_api;
select is(pg_temp.switches(:'owner', :'a'), 'idle_at_terminus=true,tracker_silent=true',
          'every switchable kind is on until turned off, in order');
select is((select string_agg(s.kind || '=' || s.enabled, ',')
           from alerts.preferences_set(:'owner', :'a', '{"tracker_silent": false}') s),
          'idle_at_terminus=true,tracker_silent=false', 'set answers every switch after the change');
select is(pg_temp.switches(:'owner', :'a'), 'idle_at_terminus=true,tracker_silent=false', 'and get reads it back');
select is(pg_temp.switches(:'manager', :'a'), 'idle_at_terminus=true,tracker_silent=true',
          'another member of the same fleet keeps their own switches');
select tap.throws_hint(format('select * from alerts.preferences_get(%L, %L)', :'owner_b', :'a'), 'RD403',
                       'not_a_member', 'a member of another fleet cannot read them');
select tap.throws_hint(format('select * from alerts.preferences_set(%L, %L, %L)', :'owner_b', :'a',
                              '{"tracker_silent": true}'), 'RD403', 'not_a_member',
                       'nor change them');
select tap.throws_hint(format('select * from alerts.preferences_set(%L, %L, %L)', :'owner', :'a',
                              '{"no_payment": false}'), 'RD400', 'preferences_invalid',
                       'a money kind is not switchable');
select tap.throws_hint(format('select * from alerts.preferences_set(%L, %L, %L)', :'owner', :'a',
                              '{"tracker_silent": "off"}'), 'RD400', 'preferences_invalid',
                       'a value that is not true or false is refused');
select tap.throws_hint(format('select * from alerts.preferences_set(%L, %L, %L)', :'owner', :'a', '{}'), 'RD400',
                       'preferences_invalid', 'an empty object is refused');
select tap.throws_hint(format('select * from alerts.preferences_set(%L, %L, %L)', :'owner', :'a',
                              '[{"tracker_silent": false}]'), 'RD400', 'preferences_invalid',
                       'a list is refused');
select tap.throws_hint(format('select * from alerts.preferences_set(%L, %L, null)', :'owner', :'a'), 'RD400',
                       'preferences_invalid', 'nothing is refused');
select is((select count(*)::integer from alerts.preferences_set(:'owner', :'a', '{"tracker_silent": false}')), 2,
          'setting a switch to what it is answers the switches');
reset role;
select is((select count(*)::integer from audit.log l
           where l.what = 'alerts.preferences_set' and l.actor = :'owner' and l.tenant = :'a'
             and l.meta -> 'switches' = '{"tracker_silent": false}'::jsonb), 1,
          'one audit row for the change and none for the repeat');
select is((select string_agg(m.kind, ',') from alerts.member_muted m where m.user_id = :'owner'), 'tracker_silent',
          'one row for the kind turned off');

set role rada_worker;
select * from alerts.raise_alert(:'a', 'tracker_silent', 'warning', 'prefs:silent', 'KDP 001A: tracker silent',
                                 'No position for over 30 minutes.', :'v1') \gset silent_
select * from alerts.raise_alert(:'a', 'no_payment', 'warning', 'prefs:money', 'KDP 001A: no M-Pesa', '',
                                 :'v1') \gset money_
reset role;
select is((select string_agg(distinct n.user_id::text, ',') from alerts.notifications n
           where n.alert_id = :'silent_alert_id'), :'manager',
          'notify_members leaves out the member who turned the kind off');
select ok((select count(*) > 0 from alerts.notifications n where n.alert_id = :'money_alert_id'
           and n.user_id = :'owner'), 'a kind that is not switchable still reaches them');

set role rada_api;
select count(*) from alerts.preferences_set(:'manager', :'a', '{"tracker_silent": false}');
reset role;
set role rada_worker;
select count(*) from alerts.notification_claim_batch('prefs', 500);
reset role;
select is((select string_agg(distinct n.status || '/' || n.last_error, ',') from alerts.notifications n
           where n.alert_id = :'silent_alert_id'), 'failed/recipient_muted',
          'a row queued before its member turned the kind off fails recipient_muted at the claim');

set role rada_api;
select is((select count(*)::integer from alerts.list_for_tenant(:'owner', :'a') l where l.kind = 'tracker_silent'), 0,
          'the list leaves a kind turned off out');
select is((alerts.alert_get(:'owner', :'a', :'silent_alert_id')).id, :'silent_alert_id'::uuid,
          'the alert still opens by its id');
select count(*) from alerts.preferences_set(:'owner', :'a', '{"tracker_silent": true, "idle_at_terminus": true}');
select is((select count(*)::integer from alerts.list_for_tenant(:'owner', :'a') l where l.kind = 'tracker_silent'), 1,
          'turned back on, the kind is listed again');
reset role;
select is((select count(*)::integer from alerts.member_muted m where m.user_id = :'owner'), 0,
          'turning a kind on removes its row');

delete from tenancy.memberships where tenant_id = :'a' and user_id = :'manager';
select is((select count(*)::integer from alerts.member_muted m where m.user_id = :'manager'), 0,
          'the switches go with the membership');

set role rada_api;
select throws_ok('select count(*) from alerts.member_muted', '42501', null,
                 'the API role cannot read the table, only the procedures');
reset role;
set role rada_worker;
select throws_ok(format('select * from alerts.preferences_set(%L, %L, %L)', :'owner', :'a',
                        '{"tracker_silent": false}'), '42501', null, 'the worker role cannot change switches');
reset role;

select * from finish();
