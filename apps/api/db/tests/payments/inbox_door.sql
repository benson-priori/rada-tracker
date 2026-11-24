-- The door a Daraja body came in on: inbox_append keeps the path's shortcode, and inbox_mark_parsed refuses to
-- credit a body paid to another shortcode, whoever judges it, the webhook or the worker's sweeper. The mismatch
-- keeps the parse as evidence and raises the same alert as a failed signature.
select plan(14);

set role rada_api;
select payments.inbox_append('daraja_c2b', '\x7b7d', '{}', '196.201.214.200', '5123456') as good \gset
select payments.inbox_append('daraja_c2b', '\x7b7d', '{}', '196.201.214.200', '5123456') as wrong \gset
select payments.inbox_append('daraja_billing', '\x7b7d', '{}', '196.201.214.200', '4123456') as blank \gset
select payments.inbox_append('daraja_c2b', '\x7b7d', '{}', '196.201.214.200') as doorless \gset
reset role;
select is((select door_shortcode from payments.inbox where id = :good), '5123456', 'the door is kept on the row');
select is((select door_shortcode from payments.inbox where id = :doorless), null,
          'the 4-argument call still stores a body, with no door');

set role rada_api;
select tap.throws_hint($$select payments.inbox_append('sms', '\x7b7d', '{}', null, '5123456')$$, 'RD400',
                       'door_invalid', 'only a Daraja confirmation has a door');
select tap.throws_hint($$select payments.inbox_append('daraja_c2b', '\x7b7d', '{}', null, '5123')$$, 'RD400',
                       'door_invalid', 'a door is 5 to 7 digits');

select is(payments.inbox_mark_parsed(:good, 'DOOR1', '{"amount_cents": 100, "trans_time": "2026-11-02T08:00:00Z",
                                                      "shortcode": "5123456"}'),
          'parsed', 'a body paid to its own door is parsed');
select is(payments.inbox_mark_parsed(:doorless, 'DOOR4', '{"amount_cents": 100, "trans_time": "2026-11-02T08:00:00Z",
                                                          "shortcode": "7000001"}'),
          'parsed', 'a row with no door is not compared');

set role rada_worker;
select is(payments.inbox_mark_parsed(:wrong, 'DOOR2', '{"amount_cents": 100, "trans_time": "2026-11-02T08:00:00Z",
                                                       "shortcode": "5123457"}'),
          'mismatch', 'the sweeper refuses a body paid to another shortcode than its door');
select is(payments.inbox_mark_parsed(:blank, 'DOOR3', '{"amount_cents": 100, "trans_time": "2026-11-02T08:00:00Z"}'),
          'mismatch', 'a body that names no shortcode is a mismatch on a door');
select tap.throws_hint(format('select payments.inbox_mark_parsed(%s, %L, %L::jsonb)', :wrong, 'DOOR2',
                              '{"amount_cents": 100, "trans_time": "2026-11-02T08:00:00Z", "shortcode": "5123456"}'),
                       'RD409', 'inbox_state', 'a mismatch cannot be judged again');
reset role;

select is((select array[status, error, trans_id, parsed ->> 'shortcode'] from payments.inbox where id = :wrong),
          array['mismatch', 'shortcode_mismatch', 'DOOR2', '5123457'],
          'the mismatch keeps the trans id and the parse as evidence');
select isnt((select processed_at from payments.inbox where id = :wrong), null, 'the mismatch is a final verdict');
select is((select array[status, error] from payments.inbox where id = :good), array['parsed', null],
          'the matching body is left for the matcher');
select is((select count(*)::integer from core.events e
           where e.type = 'security.alert' and e.aggregate = 'security:payment_signature_mismatch'
             and (e.payload ->> 'inbox_id')::bigint in (:wrong, :blank)
             and e.payload ->> 'error' = 'shortcode_mismatch' and e.payload ->> 'severity' = 'high'),
          2, 'each mismatch raises the high signature alert');
select is((select count(*)::integer from core.events e
           where e.aggregate = 'security:payment_signature_mismatch'
             and (e.payload ->> 'inbox_id')::bigint in (:good, :doorless)),
          0, 'a parsed body raises nothing');

select * from finish();
