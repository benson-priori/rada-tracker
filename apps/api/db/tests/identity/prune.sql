-- identity prunes: each call deletes at most p_limit rows, a keep that could reopen a live rate limit or drop the
-- detector's look-back is refused, and the unbounded one-argument versions are gone.
select plan(27);

delete from identity.rate_limit_hits;
delete from identity.budget_hits;
delete from identity.login_events;

select tap.throws_hint('select identity.job_prune_rate_limits(interval ''23 hours'')', 'RD400', 'window_invalid',
                       'a keep under a day would reopen every daily limit');
select tap.throws_hint('select identity.job_prune_rate_limits(interval ''31 days'')', 'RD400', 'window_invalid',
                       'a keep over 30 days is refused');
select tap.throws_hint('select identity.job_prune_rate_limits(null)', 'RD400', 'window_invalid', 'a null keep is refused');
select tap.throws_hint('select identity.job_prune_rate_limits(interval ''1 day'', 0)', 'RD400', 'limit_invalid',
                       'a zero limit is refused');
select tap.throws_hint('select identity.job_prune_rate_limits(interval ''1 day'', 100001)', 'RD400', 'limit_invalid',
                       'a limit over 100000 is refused');
select tap.throws_hint('select identity.rate_limit_hit(''tp:week'', 86401, 1)', 'RD400', 'window_invalid',
                       'a rate-limit window is at most a day, which the 1-day keep floor relies on');

select identity.rate_limit_hit('tp:day', 86400, 2);
select identity.rate_limit_hit('tp:day', 86400, 2);
update identity.rate_limit_hits set at = now() - interval '23 hours 59 minutes' where key = 'tp:day';
insert into identity.rate_limit_hits(key, at) select 'tp:old', now() - interval '25 hours' from generate_series(1, 5);
select is((select p.hits from identity.job_prune_rate_limits() p), 5, 'hits older than a day go');
select is((select count(*) from identity.rate_limit_hits where key = 'tp:day'), 2::bigint,
          'hits inside the longest window stay');
select is((select r.allowed from identity.rate_limit_hit('tp:day', 86400, 2) r), false,
          'a daily limit spent 23 h 59 m ago still refuses after the prune');

insert into identity.rate_limit_hits(key, at) select 'tp:page', now() - interval '2 days' from generate_series(1, 5);
select is((select p.hits from identity.job_prune_rate_limits(interval '1 day', 3) p), 3, 'one call deletes at most p_limit');
select is((select p.hits from identity.job_prune_rate_limits() p), 2, 'the next call takes the rest');

insert into identity.budget_hits(principal, day, count)
select '00000000-0000-4000-8000-0000000000b1', core.operating_day(now()) - d, 2 from unnest(array[0, 1, 2, 30]) d;
select is((select p.hits || '/' || p.budgets from identity.job_prune_rate_limits(interval '1 day', 1) p), '0/1',
          'one call deletes at most p_limit budgets');
select is((select p.hits || '/' || p.budgets from identity.job_prune_rate_limits() p), '0/1',
          'budgets of days that ended before the keep go');
select is((select array_agg(b.day order by b.day) from identity.budget_hits b),
          array[core.operating_day(now()) - 1, core.operating_day(now())], 'today''s and yesterday''s budgets stay');
select is((select b.count from identity.budget_hit('00000000-0000-4000-8000-0000000000b1', core.operating_day(now()), 5) b),
          3, 'today''s budget keeps its count after the prune');

select tap.throws_hint('select identity.job_prune_login_events(interval ''29 days'')', 'RD400', 'window_invalid',
                       'login events are kept at least the detector''s 30 days');
select tap.throws_hint('select identity.job_prune_login_events(interval ''731 days'')', 'RD400', 'window_invalid',
                       'and at most 730 days');
select is(identity.job_prune_login_events(interval '730 days'), 0, 'the 730-day ceiling itself is accepted');
select tap.throws_hint('select identity.job_prune_login_events(null)', 'RD400', 'window_invalid', 'a null keep is refused');
select tap.throws_hint('select identity.job_prune_login_events(interval ''90 days'', 0)', 'RD400', 'limit_invalid',
                       'a zero limit is refused');

insert into identity.login_events(kind, outcome, at)
select 'otp_verify', 'ok', now() - d * interval '1 day' from unnest(array[29, 60, 89, 91, 92]) d;
select is(identity.job_prune_login_events(), 2, 'events older than 90 days go by default');
select is(identity.job_prune_login_events(interval '30 days', 1), 1, 'one call deletes at most p_limit');
select is(identity.job_prune_login_events(interval '30 days'), 1, 'the next call takes the rest');
select is((select count(*) from identity.login_events), 1::bigint, 'the event inside the keep stays');

select hasnt_function('identity', 'job_prune_rate_limits', array['interval'], 'the unbounded rate-limit prune is gone');
select hasnt_function('identity', 'job_prune_login_events', array['interval'], 'the unbounded login-event prune is gone');


-- identity.login_events_since asks for the events after a moment in id order. at carried only a BRIN, which cannot
-- order and rechecks a whole range per hit, so the feed read the table from its oldest row and sorted what it
-- found; (at, id) bounds the scan to the window asked for.
insert into identity.login_events(kind, outcome, at)
select 'otp_verify', 'ok', now() - interval '200 days' + (g * interval '96 minutes')
from generate_series(1, 3000) g;
analyze identity.login_events;
select tap.explain_text(format($q$select e.id, e.at, e.kind, e.outcome, e.user_id, e.phone_last3, e.ip,
                                         e.user_agent, e.meta
                                  from identity.login_events e where e.at > %L::timestamptz
                                  order by e.id limit 1000$q$, now() - interval '12 hours')) as feed_plan \gset
select ok(:'feed_plan' like '%login_events_by_at_id%' and :'feed_plan' not like '%Seq Scan%',
          'the login-event feed reads only the window it asks for: ' || replace(:'feed_plan', chr(10), ' | '));

select * from finish();
