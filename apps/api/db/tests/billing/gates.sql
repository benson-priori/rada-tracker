-- The package gates on member procedures and the payment alerts job: each refuses with feature_off on its own key,
-- after the membership check, never on the staff path, and the job skips a tenant without alerts or payments,
-- failing closed on a null answer. The first two cases run on the real feature_enabled; after them it is stubbed: a
-- key is off for a tenant when '<tenant>:<key>' (or '*:<key>') is in the setting tap.gates_off.
select plan(25);

select tap.mk_tenant('Gates D') as d \gset
select tap.mk_user('owner_user') as owner_d \gset
select tap.mk_member(:'d', :'owner_d', 'owner');
set role rada_api;
select tap.throws_hint(format('select * from fleet.learned_places_list(%L, %L)', :'owner_d', :'d'), 'RD403',
                       'feature_off', 'the real gate: with no account and no choice a tenant is on Standard, '
                       'which has no learned_places');
reset role;
select tap.mk_premium(:'d');
set role rada_api;
select lives_ok(format('select * from fleet.learned_places_list(%L, %L)', :'owner_d', :'d'),
                'and a Premium choice opens the gate at once');
reset role;

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$
    select not (p_tenant::text || ':' || p_feature = any(v.off) or '*:' || p_feature = any(v.off))
    from (select string_to_array(coalesce(current_setting('tap.gates_off', true), ''), ',') as off) v
$$;

select tap.mk_tenant('Gates A') as a \gset
select tap.mk_tenant('Gates B') as b \gset
select tap.mk_tenant('Gates C') as c \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('owner_user') as owner_c \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_member(:'c', :'owner_c', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KGA 001A', null)).id as va \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KGB 001B', null)).id as vb \gset
select (fleet.vehicle_create(:'owner_c', :'c', 'KGC 001C', null)).id as vc \gset
select tap.luhn_imei('35400239567100') as da \gset
select tap.luhn_imei('35400239567200') as db \gset
select tap.luhn_imei('35400239567300') as ds \gset
select tap.mk_device(:'da', :'a', 'assigned', 'KGA 001A');
select tap.mk_device(:'db', :'b', 'assigned', 'KGB 001B');
select tap.mk_device(:'ds');
select gen_random_uuid() as nobody \gset
select set_config('tap.gates_off', concat_ws(',', :'b' || ':alerts', :'b' || ':learned_places',
                                             :'b' || ':remote_commands', :'b' || ':payments', :'c' || ':payments'),
                  false);

set role rada_api;
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L)', :'owner_b', :'b'), 'RD403',
                       'feature_off', 'alerts off: the list is refused');
select tap.throws_hint(format('select * from alerts.alert_get(%L, %L, %L)', :'owner_b', :'b', :'nobody'), 'RD403',
                       'feature_off', 'alerts off: get is refused before the lookup, so an id probes nothing');
select tap.throws_hint(format('select * from alerts.acknowledge(%L, %L, %L)', :'owner_b', :'b', :'nobody'), 'RD403',
                       'feature_off', 'alerts off: acknowledge is refused');
select tap.throws_hint(format('select * from alerts.resolve(%L, %L, %L)', :'owner_b', :'b', :'nobody'), 'RD403',
                       'feature_off', 'alerts off: resolve is refused');
select tap.throws_hint(format('select * from alerts.list_for_tenant(%L, %L)', :'owner_a', :'b'), 'RD403',
                       'not_a_member', 'a non-member is refused as a non-member and never learns the package');
select lives_ok(format('select * from alerts.list_for_tenant(%L, %L)', :'owner_c', :'c'),
                'the alerts gate reads the alerts key only: payments off leaves the list open');

select tap.throws_hint(format('select * from fleet.learned_places_list(%L, %L)', :'owner_b', :'b'), 'RD403',
                       'feature_off', 'learned_places off: the list is refused');
select tap.throws_hint(format('select * from fleet.learned_place_rename(%L, %L, %L, %L)', :'owner_b', :'b',
                              :'nobody', 'Depot'), 'RD403', 'feature_off', 'learned_places off: rename is refused');
select tap.throws_hint(format('select * from fleet.learned_place_dismiss(%L, %L, %L)', :'owner_b', :'b', :'nobody'),
                       'RD403', 'feature_off', 'learned_places off: dismiss is refused');
select tap.throws_hint(format('select * from fleet.learned_place_promote(%L, %L, %L)', :'owner_b', :'b', :'nobody'),
                       'RD403', 'feature_off', 'learned_places off: promote is refused');
select lives_ok(format('select * from fleet.learned_places_list(%L, %L)', :'owner_c', :'c'),
                'the learned places gate reads its own key only');

select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_b', :'b', :'db', 'getgps',
                              'tap'), 'RD403', 'feature_off', 'remote_commands off: a tenant command is refused');
reset role;
select is((select count(*) from devices.commands where imei = :'db'), 0::bigint, 'and nothing is queued');
set role rada_api;
select lives_ok(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getgps',
                       'tap'), 'a tenant with remote_commands sends as before');
reset role;
select set_config('tap.gates_off', current_setting('tap.gates_off') || ',*:remote_commands', false);
set role rada_api;
select lives_ok(format('select devices.enqueue_command(%L, null, %L, %L, %L)', :'super', :'ds', 'getgps', 'cli'),
                'the staff path is never gated, even with remote_commands off everywhere');

select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'owner_b', :'b',
                              :'nobody', :'nobody', 'customer called'), 'RD403', 'feature_off',
                       'payments off: assigning unmatched money is refused before the lookup');
select tap.throws_hint(format('select * from payments.cash_handin_get(%L, %L, %L, current_date)', :'owner_c', :'c',
                              :'vc'), 'RD403', 'feature_off', 'payments off: the cash hand-in read is refused');
select tap.throws_hint(format('select * from payments.cash_handin_set(%L, %L, %L, current_date, 100, null, null)',
                              :'owner_c', :'c', :'vc'), 'RD403', 'feature_off',
                       'payments off: recording a cash hand-in is refused');
reset role;
select is((select count(*) from payments.cash_handins where vehicle_id = :'vc'), 0::bigint, 'and nothing is written');
set role rada_api;
select lives_ok(format('select * from payments.cash_handin_get(%L, %L, %L, current_date)', :'owner_a', :'a', :'va'),
                'a tenant with payments reads its hand-ins as before');
reset role;

select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'va', 'till', '174371');
select fleet.vehicle_set_payment_target(:'owner_b', :'b', :'vb', 'till', '174372');
select fleet.vehicle_set_payment_target(:'owner_c', :'c', :'vc', 'till', '174373');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days'
where vehicle_id in (:'va', :'vb', :'vc');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
select v.tenant_id, v.id, 'done', now() - interval '170 minutes', now() - interval '120 minutes', 'stage-town',
       'arrived', current_date
from fleet.vehicles v where v.id in (:'va', :'vb', :'vc');
insert into payments.inbox(source, raw, received_at, status)
values ('daraja_c2b', '\x01'::bytea, now() - interval '1 minute', 'accepted');

create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$ select null::boolean $$;
set role rada_worker;
select is((select row(no_payment, low_payment, target_missing, waiting)::text
           from alerts.job_trip_payment_alerts()), '(0,0,0,0)',
          'a null answer skips every tenant: the job fails closed');
reset role;
create or replace function billing.feature_enabled(p_tenant uuid, p_feature text)
returns boolean language sql stable set search_path = pg_catalog as $$
    select not (p_tenant::text || ':' || p_feature = any(v.off) or '*:' || p_feature = any(v.off))
    from (select string_to_array(coalesce(current_setting('tap.gates_off', true), ''), ',') as off) v
$$;
select set_config('tap.gates_off', concat_ws(',', :'b' || ':alerts', :'c' || ':payments'), false);
set role rada_worker;
select is((select row(no_payment, low_payment, target_missing, waiting)::text
           from alerts.job_trip_payment_alerts()), '(1,0,0,0)',
          'only the tenant with both alerts and payments is judged, and the others are not counted');
reset role;
select is((select string_agg(tenant_id::text || '/' || kind, ',') from alerts.alerts
           where tenant_id in (:'a', :'b', :'c')), :'a' || '/no_payment',
          'alerts off and payments off each raise nothing: the payload carries takings');

select * from finish();
