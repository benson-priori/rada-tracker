-- First-password links: who may send one, one open link per user, one answer for every dead link, single use, and
-- never over a password that is already set.
select plan(23);

select tap.mk_user('staff', 'super') as sup \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'ops') as fresh \gset
select tap.mk_user('staff', 'finance') as other \gset
select tap.mk_user('owner_user') as owner \gset
select identity.staff_password_set(:'sup', :'other', repeat('h', 40));

select tap.throws_hint(format('select * from identity.staff_password_link_issue(%L, %L, %L, now() + interval ''1 day'')',
                              :'ops', :'fresh', tap.hash('t-ops')),
                       'RD403', 'permission_denied', 'ops cannot send a password link');
select tap.throws_hint(format('select * from identity.staff_password_link_issue(%L, %L, %L, now() + interval ''1 day'')',
                              :'sup', :'fresh', 'not-a-hash'),
                       'RD400', 'hash_invalid', 'the token hash must be hex sha256');
select tap.throws_hint(format('select * from identity.staff_password_link_issue(%L, %L, %L, now() + interval ''73 hours'')',
                              :'sup', :'fresh', tap.hash('t-long')),
                       'RD400', 'lifetime_invalid', 'a link lives at most 72 hours');
select tap.throws_hint(format('select * from identity.staff_password_link_issue(%L, %L, %L, now() + interval ''1 day'')',
                              :'sup', :'owner', tap.hash('t-owner')),
                       'RD404', 'user_unknown', 'only a staff user gets a password link');
select tap.throws_hint(format('select * from identity.staff_password_link_issue(%L, %L, %L, now() + interval ''1 day'')',
                              :'sup', :'other', tap.hash('t-other')),
                       'RD409', 'password_set', 'a staff user with a password gets no link');

select is((select email from identity.staff_password_link_issue(:'sup', :'fresh', tap.hash('t-1'), now() + interval '1 day')),
          (select u.email from identity.users u where u.id = :'fresh'), 'the link goes to the user''s own address');
select is((select name from identity.staff_password_link_peek(tap.hash('t-1'))),
          (select u.name from identity.users u where u.id = :'fresh'), 'an open link names its user');
select is((select count(*) from audit.log a where a.what = 'identity.staff_password_link_issued'
           and a.meta->>'user_id' = :'fresh' and a.actor = :'sup'), 1::bigint, 'sending a link is audited');
select is((select count(*) from audit.log a where a.what = 'identity.staff_password_link_issued'
           and a.meta::text like '%' || tap.hash('t-1') || '%'), 0::bigint, 'and the audit row never holds the hash');

select lives_ok(format('select * from identity.staff_password_link_issue(%L, %L, %L, now() + interval ''1 day'')',
                       :'sup', :'fresh', tap.hash('t-2')), 'a second link can be sent');
select is((select count(*) from identity.staff_password_links l
           where l.user_id = :'fresh' and l.used_at is null and l.voided_at is null), 1::bigint,
          'and it leaves one open link');
select tap.throws_hint(format('select * from identity.staff_password_link_peek(%L)', tap.hash('t-1')),
                       'RD404', 'link_invalid', 'the first link no longer opens');
select tap.throws_hint(format('select identity.staff_password_link_redeem(%L, %L)', tap.hash('t-1'), repeat('p', 40)),
                       'RD404', 'link_invalid', 'nor sets a password');
select tap.throws_hint(format('select * from identity.staff_password_link_peek(%L)', tap.hash('t-unknown')),
                       'RD404', 'link_invalid', 'an unknown link answers the same');
select tap.throws_hint(format('select identity.staff_password_link_redeem(%L, %L)', tap.hash('t-2'), 'short'),
                       'RD400', 'hash_invalid', 'the password hash must look like one');

select session_id as fresh_session from identity.session_create(:'fresh', 'staff', tap.hash('a-fresh'),
    tap.hash('r-fresh'), now() + interval '15 minutes', 3600, now() + interval '1 day', null, false, null, null) \gset
select is(identity.staff_password_link_redeem(tap.hash('t-2'), repeat('p', 40))::text, :'fresh',
          'the open link sets the password and names the user');
select is((select password_hash from identity.users u where u.id = :'fresh'), repeat('p', 40),
          'the password is the one chosen');
select ok((select revoked_at is not null from identity.sessions s where s.id = :'fresh_session'),
          'and every session the user had is signed out');
select is((select count(*) from audit.log a where a.what = 'identity.staff_password_link_redeemed'
           and a.actor = :'fresh'), 1::bigint, 'setting it is audited as the user');
select is((select count(*) from audit.log a where a.meta->>'rule' = 'staff_trust_reset'
           and a.meta->>'user' = :'fresh' and a.meta->>'what' = 'password'), 0::bigint,
          'and, being the user''s own act, raises no trust reset');
select tap.throws_hint(format('select identity.staff_password_link_redeem(%L, %L)', tap.hash('t-2'), repeat('q', 40)),
                       'RD404', 'link_invalid', 'a used link cannot set a password again');

select tap.mk_user('staff', 'ops') as late \gset
select * from identity.staff_password_link_issue(:'sup', :'late', tap.hash('t-late'), now() + interval '1 day');
select identity.staff_password_set(:'sup', :'late', repeat('s', 40));
select tap.throws_hint(format('select identity.staff_password_link_redeem(%L, %L)', tap.hash('t-late'), repeat('q', 40)),
                       'RD404', 'link_invalid', 'a link never sets a password over one set meanwhile');

select tap.mk_user('staff', 'ops') as gone \gset
select * from identity.staff_password_link_issue(:'sup', :'gone', tap.hash('t-gone'), now() + interval '1 day');
update identity.staff_password_links l set created_at = now() - interval '2 days', expires_at = now() - interval '1 day'
where l.token_hash = tap.hash('t-gone');
select tap.throws_hint(format('select * from identity.staff_password_link_peek(%L)', tap.hash('t-gone')),
                       'RD404', 'link_invalid', 'an expired link no longer opens');

select * from finish();
