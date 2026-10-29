-- alerts.raise_alert, alerts.notify_members, alerts.notification_enqueue: one row per incident, the outbox event,
-- the fan-out to the members whose role and scope cover the vehicle, idempotency on every path, every error code,
-- and no phone number anywhere in what is stored.
select plan(44);

select tap.mk_tenant('Alerts A') as a \gset
select tap.mk_tenant('Alerts B') as b \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as manager \gset
select tap.mk_user('owner_user') as viewer \gset
select tap.mk_user('owner_user') as conductor \gset
select tap.mk_user('owner_user') as other \gset
select tap.mk_user('owner_user') as outsider \gset
select tap.mk_user('owner_user') as late \gset
select tap.mk_user('owner_user') as gone \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'manager', 'manager');
select tap.mk_member(:'a', :'viewer', 'viewer');
select tap.mk_member(:'a', :'conductor', 'member', array['KDA 001A']);
select tap.mk_member(:'a', :'other', 'member', array['KDA 002A']);
select tap.mk_member(:'b', :'outsider', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'outsider', :'b', 'KDB 001B', null)).id as vb \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v1', 'done', now() - interval '2 hours', now() - interval '1 hour', 'githurai-kencom', 'arrived',
        date '2026-10-20')
returning id as trip1 \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'b', :'vb', 'done', now() - interval '2 hours', now() - interval '1 hour', 'thika-town', 'arrived',
        date '2026-10-20')
returning id as tripb \gset

set role rada_worker;
select * from alerts.raise_alert(:'a', 'no_payment', 'warning', 'no_payment:' || :'trip1', 'KDA 001A: no M-Pesa',
                                 'No fare was paid by M-Pesa on this trip.', :'v1', :'trip1',
                                 '{"route_key": "githurai-kencom"}') \gset first_
reset role;
select ok(:'first_is_new'::boolean, 'a new incident is a new alert');
select is(:'first_notifications'::integer, 3,
          'owner, manager and the conductor scoped to the plate are told; the viewer and the other plate are not');
select is((select row(status, severity, occurrences, operating_day)::text from alerts.alerts
           where id = :'first_alert_id'), '(open,warning,1,2026-10-20)',
          'stored open, on the operating day of its trip');
select is((select count(*) from core.events where type = 'alerts.raised' and payload ->> 'alert_id' = :'first_alert_id'),
          1::bigint, 'alerts.raised is on the outbox');
select is((select string_agg(distinct template || '/' || severity || '/' || status || '/' || (params ->> 'plate'), ',')
           from alerts.notifications where alert_id = :'first_alert_id'),
          'alert.no_payment/warning/queued/KDA 001A', 'each notification is queued with the template and the plate');
select ok((select bool_and(not_before <= now() and expires_at = now() + interval '12 hours'
                           and dedupe_key = 'alert:' || :'first_alert_id')
           from alerts.notifications where alert_id = :'first_alert_id'),
          'claimable now, expiring with the alert''s expiry, deduped on the alert');
select is((select array_agg(user_id order by user_id) from alerts.notifications where alert_id = :'first_alert_id'),
          (select array_agg(u order by u) from unnest(array[:'owner', :'manager', :'conductor']::uuid[]) u),
          'exactly those three members');

set role rada_worker;
select is((select row(alert_id, is_new, notifications)::text
           from alerts.raise_alert(:'a', 'no_payment', 'warning', 'no_payment:' || :'trip1', 'KDA 001A: no M-Pesa',
                                   'again', :'v1', :'trip1')),
          format('(%s,f,0)', :'first_alert_id'), 'raising the same incident again returns the same alert, not new');
reset role;
select is((select row(occurrences, body)::text from alerts.alerts where id = :'first_alert_id'),
          '(2,"No fare was paid by M-Pesa on this trip.")', 'it counts an occurrence and changes nothing else');
select is((select count(*) from alerts.notifications where alert_id = :'first_alert_id'), 3::bigint,
          'and queues nothing more');
select is((select count(*) from core.events where type = 'alerts.raised' and payload ->> 'alert_id' = :'first_alert_id'),
          1::bigint, 'nor a second event');

update alerts.alerts set status = 'resolved', resolved_at = now() where id = :'first_alert_id';
set role rada_worker;
select alerts.raise_alert(:'a', 'no_payment', 'warning', 'no_payment:' || :'trip1', 'KDA 001A: no M-Pesa', '',
                          :'v1', :'trip1');
reset role;
select is((select row(status, occurrences)::text from alerts.alerts where id = :'first_alert_id'), '(resolved,3)',
          'a resolved incident raised again stays resolved: the key names the incident');

set role rada_worker;
select * from alerts.raise_alert(:'a', 'billing.overdue', 'info', 'billing:2026-10', 'Invoice overdue', '')
    \gset fleetwide_
select is((select notifications from alerts.raise_alert(:'a', 'quiet.note', 'info', 'quiet:1', 'Stored only', '',
                                                        p_notify => false)), 0,
          'p_notify false stores the alert and tells nobody');
reset role;
select is(:'fleetwide_notifications'::integer, 2, 'a fleet-wide alert reaches unscoped members only');
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'quiet:1'), 0::bigint, 'no notification row for it');

set role rada_worker;
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', 'No Payment', 'info', 'k', 't', ''),
                       'RD400', 'kind_invalid', 'a kind outside [a-z_.] is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', repeat('k', 35), 'info', 'k', 't', ''),
                       'RD400', 'kind_invalid', 'a kind longer than 34, which would make a template over 40, is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', 'k', 'urgent', 'k', 't', ''),
                       'RD400', 'severity_invalid', 'an unknown severity is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', 'k', 'info', '', 't', ''),
                       'RD400', 'dedupe_key_invalid', 'an empty dedupe key is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', 'k', 'info', 'k', '', ''),
                       'RD400', 'text_invalid', 'an empty title is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', 'k', 'info', 'k', 't',
                              'call the driver on +254712345678'),
                       'RD400', 'text_invalid', 'a body carrying a phone number is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L, p_payload => %L)', :'a', 'k', 'info', 'k', 't', '', '[]'),
                       'RD400', 'payload_invalid', 'a payload that is not an object is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L, p_expires_in => %L)', :'a', 'k', 'info', 'k', 't', '', '1 minute'),
                       'RD400', 'expiry_invalid', 'an expiry under 5 minutes is refused');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', gen_random_uuid(), 'k', 'info', 'k', 't', ''),
                       'RD404', 'tenant_not_found', 'an unknown tenant is not found');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L, %L)', :'a', 'k', 'info', 'k', 't', '', :'vb'),
                       'RD404', 'vehicle_not_found', 'another tenant''s vehicle is not found');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L, %L, %L)', :'a', 'k', 'info', 'k', 't', '', :'v1', :'tripb'),
                       'RD404', 'trip_not_found', 'a trip of another vehicle is not found');
select tap.throws_hint(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L, null, %L)', :'a', 'k', 'info', 'k', 't', '', :'trip1'),
                       'RD404', 'trip_not_found', 'a trip without its vehicle is not found');
reset role;
set role rada_api;
select throws_ok(format('select alerts.raise_alert(%L, %L, %L, %L, %L, %L)', :'a', 'k', 'info', 'k', 't', ''),
                 '42501', null, 'the api cannot raise alerts');
reset role;

insert into tenancy.memberships(tenant_id, user_id, role, status) values (:'a', :'gone', 'manager', 'active');
update identity.users set status = 'disabled' where id = :'gone';
set role rada_worker;
select is(alerts.notify_members(:'a', :'v1', 'vehicles_edit', 'install.done', '{"plate": "KDA 001A"}', 'install:1'), 2,
          'an install notice reaches the roles holding vehicles_edit, and not a disabled user');
select is(alerts.notify_members(:'a', :'v1', 'vehicles_edit', 'install.done', '{"plate": "KDA 001A"}', 'install:1'), 0,
          'repeating it queues nothing');
reset role;
select tap.mk_member(:'a', :'late', 'manager');
set role rada_worker;
select is(alerts.notify_members(:'a', :'v1', 'vehicles_edit', 'install.done', '{"plate": "KDA 001A"}', 'install:1'), 1,
          'a member added since is queued by the repeat');
select tap.throws_hint(format('select alerts.notify_members(%L, null, %L, %L, %L, %L)', :'a', 'customer_billing_edit', 't.x', '{}', 'k'),
                       'RD400', 'permission_invalid', 'a staff permission is not a tenant permission');
select tap.throws_hint(format('select alerts.notify_members(%L, null, %L, %L, %L, %L)', :'a', 'alerts_manage', 't.x', '{"to": "0712345678"}', 'k'),
                       'RD400', 'params_invalid', 'params carrying a phone number are refused');
select tap.throws_hint(format('select alerts.notify_members(%L, null, %L, %L, %L, %L)', :'a', 'alerts_manage', 't.x', '[]', 'k'),
                       'RD400', 'params_invalid', 'params that are not an object are refused');
select tap.throws_hint(format('select alerts.notify_members(%L, null, %L, %L, %L, %L)', :'a', 'alerts_manage', 'Install Done', '{}', 'k'),
                       'RD400', 'template_invalid', 'a template outside [a-z_.] is refused');
select tap.throws_hint(format('select alerts.notify_members(%L, %L, %L, %L, %L, %L)', :'a', :'vb', 'alerts_manage', 't.x', '{}', 'k'),
                       'RD404', 'vehicle_not_found', 'another tenant''s vehicle is not found');
select tap.throws_hint(format('select alerts.notify_members(%L, null, %L, %L, %L, %L, p_alert => %L)', :'a', 'alerts_manage', 't.x', '{}', 'k', gen_random_uuid()),
                       'RD404', 'alert_not_found', 'an unknown alert is not found');

select * from alerts.notification_enqueue(:'a', :'owner', 'invite.sent', '{"tenant": "Alerts A"}', 'invite:1') \gset enq_
select is((select row(notification_id, status, is_new)::text
           from alerts.notification_enqueue(:'a', :'owner', 'invite.sent', '{"tenant": "Alerts A"}', 'invite:1')),
          format('(%s,queued,f)', :'enq_notification_id'), 'enqueue is idempotent and returns the existing row');
reset role;
select ok(:'enq_is_new'::boolean, 'the first enqueue created it');
set role rada_worker;
select tap.throws_hint(format('select alerts.notification_enqueue(%L, %L, %L, %L, %L)', :'a', :'outsider', 't.x', '{}', 'k'),
                       'RD404', 'user_not_found', 'a user who is not a member of the tenant is not found');
select tap.throws_hint(format('select alerts.notification_enqueue(%L, %L, %L, %L, %L)', :'a', :'gone', 't.x', '{}', 'k'),
                       'RD404', 'user_not_found', 'a disabled user is not found');
select tap.throws_hint(format('select alerts.notification_enqueue(%L, %L, %L, %L, %L, %L)', :'a', :'owner', 't.x', '{}', 'k', 'push'),
                       'RD400', 'channel_invalid', 'a channel other than sms is refused');
reset role;

select is(array[alerts.phone_shaped('+254712345678'), alerts.phone_shaped('call 0712345678 now'),
                alerts.phone_shaped('{"n": 254112345678}'), alerts.phone_shaped('{"id": "1b2c3d4e-0000-4000-8000-254712345678"}'),
                alerts.phone_shaped('imei 356307042441013'), alerts.phone_shaped('2547***333'),
                alerts.phone_shaped('KDA 001A')],
          array[true, true, true, false, false, false, false],
          'phone-shaped: E.164 and Kenyan forms are caught; a uuid group, an IMEI, a masked payer and a plate are not');
select is((select count(*) from alerts.notifications where alerts.phone_shaped(params::text)), 0::bigint,
          'no stored notification carries a phone number');

select * from finish();
