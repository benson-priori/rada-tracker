-- core.sms_wording_get, sms_wordings_list, sms_wording_history and sms_wording_set: the seed, the staff gate, the
-- version check, the placeholder backstop, the history, the audit row and the guarded-key alert with its notify
-- list.
select plan(35);

select tap.mk_user('staff', 'ops') as ops_new \gset
select tap.staff_trust(tap.mk_user('staff', 'ops')) as ops_trusted \gset
select tap.mk_user('staff', 'ops') as ops_other \gset
select tap.mk_user('staff', 'super') as super_a \gset
select tap.mk_user('staff', 'super') as super_off \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('owner_user') as owner \gset
update identity.users set status = 'disabled' where id = :'super_off';

select is((select count(*)::integer from core.sms_wordings), 21, 'twenty-one keys are seeded');
select is((select string_agg(key, ' ' order by key) from core.sms_wordings where guarded),
          'billing.features_paused billing.invoice_due billing.invoice_due_soon billing.invoice_issued '
          'billing.invoice_overdue identity.invite identity.phone_approved identity.phone_change_code identity.phone_changed '
          'identity.sign_in_code identity.step_up_code security.alert '
          'tenancy.ownership_transferred tenancy.transfer_offer tenancy.transfer_started_owner',
          'the six identity keys, the five billing keys with the payment instruction, the security alert and the three ownership-transfer keys are guarded');
select is((select count(*)::integer from core.sms_wordings where version = 1 and updated_by is null), 21,
          'every seed is version 1 with no author');
select is((select count(*)::integer from core.sms_wording_versions v join core.sms_wordings w using (key)
           where v.version = 1 and v.body = w.body), 21, 'and each seed is the first version in the history');

select is((select row(g.text, g.version)::text from core.sms_wording_get('identity.sign_in_code') g),
          '("Rada code: {code}. It expires in 10 minutes. Never share it with anyone.",1)',
          'get answers the text in force and its version');
select is((select count(*)::integer from core.sms_wording_get('identity.no_such_key')), 0,
          'an unknown key has no row, so the reader sends its seed');

select is((select count(*)::integer from core.sms_wordings_list(:'ops_new')), 21, 'staff with platform_settings list all');
select is((select string_agg(l.key, ' ') from (select key from core.sms_wordings_list(:'super_a') limit 2) l),
          'alert.idle_at_terminus alert.low_payment', 'by key');
select tap.throws_hint(format('select core.sms_wordings_list(%L)', :'finance'), 'RD403', 'permission_denied',
                       'finance does not hold platform_settings');
select tap.throws_hint(format('select core.sms_wordings_list(%L)', :'owner'), 'RD403', 'not_staff',
                       'a fleet owner is not staff');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'support', 'alert.low_payment',
                              'Rada: {title}! {body}'), 'RD403', 'permission_denied', 'support cannot set');

select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'alert.nope', 'Rada'),
                       'RD404', 'wording_not_found', 'set: an unknown key');
select tap.throws_hint(format('select * from core.sms_wording_history(%L, %L)', :'ops_new', 'alert.nope'),
                       'RD404', 'wording_not_found', 'history: an unknown key');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, null, 1)', :'ops_new', 'alert.low_payment'),
                       'RD400', 'text_invalid', 'a null text');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'alert.low_payment', ''),
                       'RD400', 'text_invalid', 'an empty text');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'alert.low_payment',
                              'Rada: {title}. {body}' || repeat('x', 980)),
                       'RD400', 'text_invalid', 'a text over 1000 characters');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'alert.low_payment',
                              'Rada: {title}.'), 'RD400', 'placeholders_changed', 'a placeholder dropped');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'alert.low_payment',
                              'Rada: {title}. {body} {plate}'), 'RD400', 'placeholders_changed',
                       'a placeholder added');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'alert.low_payment',
                              'Rada: {title}. {body} {Body}'), 'RD400', 'placeholders_changed',
                       'a brace outside a bare placeholder');

select is((select row(s.key, s.text, s.version, s.guarded, s.updated_by = :'ops_new')::text
           from core.sms_wording_set(:'ops_new', 'alert.low_payment', 'Rada low takings: {title}. {body}', 1) s),
          '(alert.low_payment,"Rada low takings: {title}. {body}",2,f,t)',
          'an unguarded key needs no 72 hours: version 2, by its author');
select is((select g.text from core.sms_wording_get('alert.low_payment') g), 'Rada low takings: {title}. {body}',
          'and the reader sees it at once');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_other', 'alert.low_payment',
                              'Rada: {body}. {title}'), 'RD409', 'stale_version', 'a save from version 1 is stale');
select is((select s.version from core.sms_wording_set(:'ops_other', 'alert.low_payment',
                                                      'Rada low takings: {title}. {body}', 1) s), 2,
          'the text in force saved again answers the row, whatever the version');
select is((select string_agg(h.version::text, ' ') from core.sms_wording_history(:'ops_new', 'alert.low_payment') h),
          '2 1', 'and wrote nothing: the history is 2 then 1');
select is((select string_agg(h.version::text, ' ')
           from core.sms_wording_history(:'ops_new', 'alert.low_payment', 2) h), '1', 'p_before pages below it');
select is((select string_agg(h.version::text, ' ')
           from core.sms_wording_history(:'ops_new', 'alert.low_payment', null, 0) h), '2',
          'a limit under 1 is clamped to 1');
select is((select count(*)::integer from audit.log l
           where l.what = 'core.sms_wording_set' and l.actor = :'ops_new' and l.meta ->> 'key' = 'alert.low_payment'
             and l.meta ->> 'old' = 'Rada: {title}. {body}' and l.meta ->> 'new' = 'Rada low takings: {title}. {body}'
             and (l.meta ->> 'version')::integer = 2 and (l.meta ->> 'was')::integer = 1), 1,
          'one audit row with the old and the new text');
select is((select count(*)::integer from core.events e where e.aggregate = 'security:sms_wording_changed'), 0,
          'an unguarded key raises no security alert');

select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'identity.sign_in_code',
                              'Rada code: {code}. Valid for 5 minutes. Never share it with anyone.'),
                       'RD403', 'staff_untrusted', 'an identity key refuses an account in its first 72 hours');
select tap.throws_hint(format('select core.sms_wording_set(%L, %L, %L, 1)', :'ops_new', 'billing.invoice_due',
                              'Rada: {amount_cents} is due today, {due_on}. Pay to paybill {paybill}, account {account}.'),
                       'RD403', 'staff_untrusted', 'as does a billing key, which carries the payment instruction');
select tap.throws_hint(format('select core.sms_wording_set(identity.bootstrap_actor(), %L, %L, 1)',
                              'identity.sign_in_code',
                              'Rada code: {code}. Valid for 5 minutes. Never share it with anyone.'),
                       'RD403', 'staff_untrusted', 'and the setup account');
select is((select s.version from core.sms_wording_set(:'ops_trusted', 'identity.sign_in_code',
                                                      'Rada code: {code}. Valid for 5 minutes. Never share it with anyone.',
                                                      1) s), 2, 'a trusted holder changes an identity key');

create temp table alert as
    select e.payload from core.events e
    where e.type = 'security.alert' and e.aggregate = 'security:sms_wording_changed'
      and e.payload ->> 'key' = 'identity.sign_in_code';
select is((select count(*)::integer || ' ' || min(payload ->> 'severity') || ' ' || min(payload ->> 'new') from alert),
          '1 high Rada code: {code}. Valid for 5 minutes. Never share it with anyone.',
          'one high security alert carrying the new text');
select ok((select payload -> 'notify' ? :'ops_new' and payload -> 'notify' ? :'ops_other'
                  and payload -> 'notify' ? :'super_a' from alert),
          'notify names the other platform_settings holders and every super, trusted or not');
select ok((select not (payload -> 'notify' ? :'ops_trusted') and not (payload -> 'notify' ? :'finance')
                  and not (payload -> 'notify' ? :'support') and not (payload -> 'notify' ? :'super_off')
           from alert),
          'and never the author, staff without platform_settings or a disabled account');

select * from finish();
