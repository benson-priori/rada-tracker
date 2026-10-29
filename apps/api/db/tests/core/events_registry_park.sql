-- Outbox registry and park: a consumer registers at the head or the tail, an ack never passes what a claim
-- delivered, a poisoned head event is parked with the cursor moved past it, an operator hands it back through the
-- retry channel, and the prune keeps a parked event. Committed events are simulated with explicit xids far below
-- the horizon; the one appended through core.events_append belongs to this test's open transaction.
select plan(41);

delete from core.event_cursors;
delete from core.events;
insert into core.events(aggregate, type, xid) values ('p', 'p.one', '10') returning id as e1 \gset
insert into core.events(aggregate, type, xid) values ('p', 'p.two', '10') returning id as e2 \gset
insert into core.events(aggregate, type, xid) values ('p', 'p.three', '20') returning id as e3 \gset
set role rada_owner;
select core.events_append('p', 'p.open') as open_id \gset
reset role;

set role rada_worker;
select tap.throws_hint($$select core.events_register('Upper', 'head')$$, 'RD400', 'consumer_invalid',
                       'a name outside the grammar is refused');
select tap.throws_hint($$select core.events_register('h', null)$$, 'RD400', 'start_invalid',
                       'the start is required: no default picks head or tail for the caller');
select tap.throws_hint($$select core.events_register('h', 'middle')$$, 'RD400', 'start_invalid',
                       'the start is head or tail');
select tap.throws_hint($$select count(*) from core.events_claim('nobody', 1)$$, 'RD404', 'consumer_unknown',
                       'a claim never registers: an unknown consumer is refused');
select tap.throws_hint($$select core.events_ack('nobody', 1)$$, 'RD404', 'consumer_unknown',
                       'so is its ack');
select tap.throws_hint($$select core.events_parked_done('nobody', 1)$$, 'RD404', 'consumer_unknown',
                       'and the end of a retry');
select core.events_register('h', 'head');
select core.events_register('t', 'tail');
reset role;
select throws_ok($$insert into core.event_cursors(consumer) values ('Upper Case')$$, '23514', null,
                 'the table holds the name grammar too');
select is((select string_agg(consumer || '=' || last_id, ',' order by consumer) from core.event_cursors),
          'h=0,t=' || :e3,
          'head starts before every event; tail after the newest deliverable one, not the open writer''s');

set role rada_api;
select throws_ok($$select core.events_register('a', 'head')$$, '42501', null, 'the api role cannot register');
set role rada_worker;
select core.events_ack('h', :e1);
reset role;
select is((select last_id from core.event_cursors where consumer = 'h'), 0::bigint,
          'an ack before any claim is ignored');

set role rada_worker;
select is(array(select type from core.events_claim('t', 10)), '{}'::text[],
          'a tail consumer gets nothing from before it registered');
select is(array(select type from core.events_claim('h', 1)), array['p.one'], 'a head consumer gets the oldest event');
select core.events_ack('h', :e2);
reset role;
select is((select last_id from core.event_cursors where consumer = 'h'), 0::bigint,
          'an ack past the last delivered event is ignored');
set role rada_worker;
select core.events_ack('h', :e1);
select core.events_register('h', 'tail');
reset role;
select is((select last_id from core.event_cursors where consumer = 'h'), :e1::bigint,
          'the ack of a delivered event moves the cursor, and registering again does not');

set role rada_worker;
select tap.throws_hint(format('select core.events_park(%L, %s, 5, %L)', 'h', :e2, 'boom'), 'RD409', 'park_not_head',
                       'an event no claim delivered cannot be parked');
select count(*) from core.events_claim('h', 10);
select tap.throws_hint(format('select core.events_park(%L, %s, 5, %L)', 'h', :e3, 'boom'), 'RD409', 'park_not_head',
                       'only the next event can be parked, so nothing before it is skipped');
select tap.throws_hint(format('select core.events_park(%L, %s, 0, %L)', 'h', :e2, 'boom'), 'RD400',
                       'attempts_invalid', 'attempts are 1..1000');
select tap.throws_hint(format('select core.events_park(%L, %s, 5, %L)', 'h', :e2, 'Card 4111 declined'), 'RD400',
                       'error_invalid', 'the error is a code, never a message');
select tap.throws_hint(format('select core.events_park(%L, %s, 5, %L)', 'nobody', :e2, 'boom'), 'RD404',
                       'consumer_unknown', 'a park names a registered consumer');
select core.events_park('h', :e2, 5, 'runtime_error');
select core.events_park('h', :e2, 9, 'other_error');
reset role;
select is((select last_id from core.event_cursors where consumer = 'h'), :e2::bigint,
          'the park moves the cursor past the event');
select is((select string_agg(state || ':' || attempts || ':' || error, ',') from core.events_parked),
          'parked:5:runtime_error', 'a repeated park changes nothing');

set role rada_worker;
select is(array(select type from core.events_claim('h', 10)), array['p.three'],
          'the stream goes on past the parked event');
select is((select parked from core.events_backlog() where consumer = 'h'), 1::bigint, 'the backlog counts the park');
select is((select string_agg(consumer || ':' || event_id || ':' || type || ':' || attempts || ':' || error || ':'
                             || state, ',') from core.events_parked_list(null, 10)),
          'h:' || :e2 || ':p.two:5:runtime_error:parked', 'the operator list names the park and its error');
select is((select count(*) from core.events_claim_unparked('h', 10)), 0::bigint,
          'a parked event is not retried until an operator unparks it');
select tap.throws_hint(format('select core.events_parked_done(%L, %s)', 'h', :e2), 'RD409', 'park_not_retrying',
                       'a park nobody released cannot be ended');
select tap.throws_hint(format('select core.events_unpark(%L, %s)', 'h', :e3), 'RD404', 'parked_not_found',
                       'only a parked event can be unparked');
select tap.throws_hint($$select count(*) from core.events_claim_unparked('nobody', 10)$$, 'RD404',
                       'consumer_unknown', 'the retry channel names a registered consumer');
select core.events_unpark('h', :e2);
select core.events_unpark('h', :e2);
reset role;
select is((select string_agg(meta ->> 'consumer' || ':' || (meta ->> 'event_id') || ':' || (meta ->> 'attempts'), ',')
           from audit.log where what = 'core.events_unpark'), 'h:' || :e2 || ':5',
          'the release is audited once, though it was asked twice');
set role rada_worker;
select is(array(select type from core.events_claim_unparked('h', 10)), array['p.two'],
          'an unparked event comes back through the retry channel, and a repeated unpark changes nothing');
select is((select parked from core.events_backlog() where consumer = 'h'), 0::bigint,
          'a released event no longer counts as parked');
select core.events_park('h', :e2, 6, 'still_failing');
reset role;
select is((select state || ':' || attempts || ':' || error from core.events_parked where event_id = :e2),
          'parked:6:still_failing', 'a failed retry parks it again with the new attempts, though it is not the head');
select is((select last_id from core.event_cursors where consumer = 'h'), :e2::bigint,
          '... and leaves the cursor where it is');

set role rada_worker;
select core.events_unpark('h', :e2);
select core.events_parked_done('h', :e2);
select core.events_parked_done('h', :e2);
reset role;
select is((select count(*) from core.events_parked), 0::bigint,
          'a retry that worked ends the park, and a repeat is a no-op');

set role rada_worker;
select core.events_park('h', :e3, 5, 'boom');
reset role;
update core.events set created_at = now() - interval '30 days' where type like 'p.%';
set role rada_worker;
select is(core.job_prune_events(interval '7 days'), 2::bigint,
          'the prune deletes what every cursor passed, except the parked event');
reset role;
select is(array(select type from core.events where type like 'p.%' order by id), array['p.three', 'p.open'],
          '... which survives with the events past the cursors');

set role rada_worker;
select throws_ok($$select core.events_retire('h')$$, '42501', null, 'no process role can retire a consumer');
reset role;
set role rada_owner;
select core.events_retire('h');
select tap.throws_hint($$select core.events_retire('h')$$, 'RD404', 'consumer_unknown',
                       'retiring an unknown consumer says so');
reset role;
select is((select count(*) from core.events_parked), 0::bigint, 'a retired consumer''s parked events go with it');
select is((select row(meta ->> 'consumer', meta ->> 'parks')::text from audit.log where what = 'core.events_retire'),
          '(h,1)', 'the retire is audited with how many parks went');
select is((select string_agg(consumer, ',') from core.event_cursors), 't', 'and only the other consumer is left');

select * from finish();
