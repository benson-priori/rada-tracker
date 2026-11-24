-- Push follows the phone's session. For each way the mobile session on a member's only phone ends (sign-out,
-- signing out everywhere, a reused refresh token, a PIN lockout, the user disabled and enabled again, the last
-- membership removed and the member added elsewhere, plain expiry), notify_members queues the SMS alone, the channel
-- the member gets without the app, while the token stays stored. A push row queued before the session ended fails
-- no_push_token at the claim. A phone still signed in keeps its push, and signing in on a signed-out phone again
-- brings push back.
select plan(13);

update alerts.settings set quiet_start = '00:00', quiet_end = '00:00';
delete from alerts.tenant_days;
select tap.mk_user('staff', 'ops') as ops \gset

create function pg_temp.armed(p_label text, p_role text default 'owner')
returns table(tenant uuid, who uuid, device uuid, mobile uuid)
language plpgsql as $$
declare
    v_web uuid;
begin
    tenant := tap.mk_tenant('Push ' || p_label);
    who := tap.mk_user('owner_user');
    perform tap.mk_member(tenant, who, p_role);
    device := gen_random_uuid();
    select s.session_id into v_web
    from identity.session_create(who, 'web', tap.hash('at-w-' || p_label), tap.hash('rt-w-' || p_label),
                                 now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false,
                                 '1.2.3.4', 'tap-ua') s;
    perform identity.pin_device_register(who, v_web, device, tap.hash('ds-' || p_label), 'phone', 'android');
    select s.session_id into mobile
    from identity.session_create(who, 'mobile', tap.hash('at-m-' || p_label), tap.hash('rt-m-' || p_label),
                                 now() + interval '15 minutes', 1800, now() + interval '30 days', device, false,
                                 '1.2.3.4', 'tap-ua') s;
    perform identity.push_token_set(who, mobile, 'ExponentPushToken[' || md5('push-' || p_label) || ']');
    return next;
end $$;

create function pg_temp.fanout(p_tenant uuid, p_user uuid, p_key text) returns text
language plpgsql as $$
begin
    perform alerts.notify_members(p_tenant, null, 'vehicles_edit', 'test.p', '{}', p_key);
    return (select string_agg(n.channel, ' ' order by n.channel) from alerts.notifications n
            where n.tenant_id = p_tenant and n.user_id = p_user and n.dedupe_key = p_key);
end $$;

select * from pg_temp.armed('live') \gset live_
select * from pg_temp.armed('out') \gset out_
select * from pg_temp.armed('all') \gset all_
select * from pg_temp.armed('reuse') \gset reuse_
select * from pg_temp.armed('lock') \gset lock_
select * from pg_temp.armed('off') \gset off_
select * from pg_temp.armed('gone', 'manager') \gset gone_
select * from pg_temp.armed('old') \gset old_

select is((select string_agg(pg_temp.fanout(v.tenant, v.who, 'before'), ',' order by v.n)
           from (values (1, :'live_tenant'::uuid, :'live_who'::uuid), (2, :'out_tenant', :'out_who'),
                        (3, :'all_tenant', :'all_who'), (4, :'reuse_tenant', :'reuse_who'),
                        (5, :'lock_tenant', :'lock_who'), (6, :'off_tenant', :'off_who'),
                        (7, :'gone_tenant', :'gone_who'), (8, :'old_tenant', :'old_who')) v(n, tenant, who)),
          'push sms,push sms,push sms,push sms,push sms,push sms,push sms,push sms',
          'with each phone signed in, every member gets push beside the SMS');

select identity.session_revoke(:'out_who', :'out_mobile');
select is(pg_temp.fanout(:'out_tenant', :'out_who', 'after'), 'sms', 'signed out of the phone: the SMS alone');
select is((select count(*)::integer from identity.push_tokens where device_id = :'out_device' and disabled_at is null), 1,
          'the token is kept, only unused');

select identity.sessions_revoke_all(:'all_who', :'all_who');
select is(pg_temp.fanout(:'all_tenant', :'all_who', 'after'), 'sms', 'signed out everywhere: the SMS alone');

select outcome from identity.session_refresh(tap.hash('rt-m-reuse'), tap.hash('at-m-reuse-2'), tap.hash('rt-m-reuse-2'),
    now() + interval '15 minutes', tap.hash('ds-reuse'), '1.2.3.4', 'tap-ua');
select outcome from identity.session_refresh(tap.hash('rt-m-reuse'), tap.hash('at-m-reuse-3'), tap.hash('rt-m-reuse-3'),
    now() + interval '15 minutes', tap.hash('ds-reuse'), '1.2.3.4', 'tap-ua');
select is(pg_temp.fanout(:'reuse_tenant', :'reuse_who', 'after'), 'sms',
          'a reused refresh token revoked the phone''s session: the SMS alone');

select identity.pin_device_lockout(:'lock_device', tap.hash('ds-lock'));
select is(pg_temp.fanout(:'lock_tenant', :'lock_who', 'after'), 'sms', 'the phone locked after wrong PINs: the SMS alone');

select identity.user_set_status(:'ops', :'off_who', 'disabled');
select identity.user_set_status(:'ops', :'off_who', 'active');
select is(pg_temp.fanout(:'off_tenant', :'off_who', 'after'), 'sms',
          'disabled and enabled again, the phone stays signed out: the SMS alone');

select tap.mk_user('owner_user') as boss \gset
select tap.mk_member(:'gone_tenant', :'boss', 'owner');
select tenancy.member_remove(:'boss', :'gone_tenant', :'gone_who');
select tap.mk_tenant('Push gone again') as again \gset
select tap.mk_member(:'again', :'gone_who', 'manager');
select is(pg_temp.fanout(:'again', :'gone_who', 'after'), 'sms',
          'removed from the last tenant and added to another: the SMS alone');

update identity.sessions set absolute_expires_at = now() - interval '1 second' where id = :'old_mobile';
select is(pg_temp.fanout(:'old_tenant', :'old_who', 'after'), 'sms', 'the phone''s session expired: the SMS alone');

select is(pg_temp.fanout(:'live_tenant', :'live_who', 'after'), 'push sms', 'a phone still signed in keeps its push');

set role rada_worker;
select count(*) from alerts.notification_claim_batch('w1', 500, 120);
reset role;
select is((select string_agg(t.name || ':' || n.status || ':' || coalesce(n.last_error, '-'), ',' order by t.name)
           from alerts.notifications n join tenancy.tenants t on t.id = n.tenant_id
           where n.channel = 'push' and n.dedupe_key = 'before'),
          'Push all:failed:no_push_token,Push gone:failed:recipient_inactive,Push live:claimed:-,'
          'Push lock:failed:no_push_token,Push off:failed:no_push_token,Push old:failed:no_push_token,'
          'Push out:failed:no_push_token,Push reuse:failed:no_push_token',
          'a push row queued before its phone''s session ended is never sent');
select is((select count(*)::integer from alerts.notifications
           where channel = 'sms' and dedupe_key = 'after' and status = 'claimed'), 8,
          'and every member''s SMS after it is claimed');

select session_id as out_again from identity.session_create(:'out_who', 'mobile', tap.hash('at-m-out-2'),
    tap.hash('rt-m-out-2'), now() + interval '15 minutes', 1800, now() + interval '30 days', :'out_device', false,
    '1.2.3.4', 'tap-ua') \gset
select is(pg_temp.fanout(:'out_tenant', :'out_who', 'again'), 'push sms',
          'signing in on that phone again brings push back');

select * from finish();
