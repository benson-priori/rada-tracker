-- alerts.notification_claim_batch and an alert closed in the app before its SMS went out: resolved fails the rows
-- alert_resolved, acknowledged fails them alert_acknowledged unless critical, and neither takes a slot of the
-- tenant's daily cap. Open alerts, critical acknowledged ones and rows with no alert are claimed as before.
select plan(8);

update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
select tap.mk_tenant('Closed alerts') as a \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as manager \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'manager', 'manager');
select (fleet.vehicle_create(:'owner', :'a', 'KDC 001C', null)).id as v1 \gset

select alert_id as acked from alerts.raise_alert(:'a', 'no_payment', 'warning', 'closed:acked', 'KDC 001C: no M-Pesa',
                                                 'No fare was paid by M-Pesa on this trip.', :'v1') \gset
select alert_id as resolved from alerts.raise_alert(:'a', 'no_payment', 'warning', 'closed:resolved',
                                                    'KDC 001C: no M-Pesa', 'No fare was paid.', :'v1') \gset
select alert_id as critical from alerts.raise_alert(:'a', 'no_payment', 'critical', 'closed:critical',
                                                    'KDC 001C: no M-Pesa', 'No fare was paid.', :'v1') \gset
select alert_id as open_alert from alerts.raise_alert(:'a', 'no_payment', 'warning', 'closed:open', 'KDC 001C: no M-Pesa',
                                                'No fare was paid.', :'v1') \gset
select alerts.notify_members(:'a', :'v1', 'alerts_manage', 'test.n', '{}', 'closed:plain');
select alerts.acknowledge(:'owner', :'a', :'acked');
select alerts.acknowledge(:'owner', :'a', :'critical');
select alerts.resolve(:'owner', :'a', :'resolved');

create temp table claimed as select * from alerts.notification_claim_batch('w1', 500);
create temp table ntf as
    select n.alert_id, n.status, n.last_error, n.cap_day, n.template from alerts.notifications n
    where n.tenant_id = :'a';

select is((select string_agg(distinct status || ' ' || last_error, ', ') from ntf where alert_id = :'acked'),
          'failed alert_acknowledged', 'an acknowledged warning is failed alert_acknowledged');
select is((select count(*)::integer from claimed where alert_id = :'acked'), 0, 'and none of its rows is claimed');
select is((select string_agg(distinct status || ' ' || last_error, ', ') from ntf where alert_id = :'resolved'),
          'failed alert_resolved', 'a resolved alert is failed alert_resolved');
select is((select count(*)::integer from ntf where alert_id in (:'acked', :'resolved') and cap_day is not null), 0,
          'neither took a slot of the tenant''s daily cap');
select ok((select count(*) from claimed where alert_id = :'critical') > 0
          and (select count(*) from claimed where alert_id = :'critical')
              = (select count(*) from ntf where alert_id = :'critical'),
          'an acknowledged critical alert still goes out to everyone');
select ok((select count(*) from claimed where alert_id = :'open_alert') > 0
          and (select count(*) from claimed where alert_id = :'open_alert')
              = (select count(*) from ntf where alert_id = :'open_alert'),
          'an open alert goes out as before');
select ok((select count(*) from claimed where alert_id is null and template = 'test.n') > 0,
          'a row with no alert is unaffected');
select is((select count(*)::integer from ntf where alert_id in (:'critical', :'open_alert') and status <> 'claimed'), 0,
          'and nothing else was failed or parked');

select * from finish();
