-- billing.job_invariants: what must hold of billing's figures and of the work that moves them, as a gauge.
-- Callers: rada_worker, every 15 minutes, which exports each row as rada_billing_invariant_failing{check}; the runbook
-- calls it by hand as the worker.
-- Parameters: none. Every window is measured back from now().
-- Returns: the same 36 rows in the same order, each with how many things fail its check (0 when it holds). The names
-- are metric labels, in the worker's constant and in ops' alert rules, so a rename goes to both in one batch.
-- Raises: nothing. It writes nothing, and reads every tenant under bypass in one snapshot.
-- Checks (section 6.4), and what one failing counts:
--  undecided_after_0600      an account whose next boundary (mark or period start) reached 06:00 on its day undecided,
--                            or a tenant with billing started and a link for 6 hours and still no account.
--  period_chain_broken       a tenant whose periods leave a gap or overlap, whose next start is not its last period's
--                            end, or whose block_from or next_mark_on does not fit its tail: a billable tail's block
--                            starts at its start or at a mark reached while the tenant was active, its next mark is
--                            one of its marks, and every mark between the two was passed while the tenant was not
--                            active (section 3.6). Any other tail has neither.
--  paid_mismatch             an invoice whose paid_cents is not the sum of its allocations.
--  net_mismatch              an invoice whose total is not the sum of its lines.
--  receipt_overallocated     a receipt whose allocated_cents or refunded_cents (pending and applied refunds) is not
--                            the sum of its rows, or whose rows sum above its amount.
--  allocation_misplaced      a receipt with a (receipt, invoice) pair whose net is negative, or non-zero while the
--                            receipt is not active or belongs to another tenant.
--  receipt_held_1d           a receipt held, and received more than a day ago, while 6 of its 7 days to be refunded
--                            are still left.
--  collection_unreceipted_5m a collection payment with no receipt 5 minutes after it was stored.
--  collection_duplicate_mismatch  a collection payment with an accepted inbox row of its TransID, not its own, whose
--                            amount or shortcode differs (compared as jsonb, so a malformed body cannot fail the
--                            check): while its receipt is missing, pending, unverified or held, otherwise for 7 days
--                            after that row arrived.
--  set_aside                 an account or a collection payment a job set aside.
--  pause_blocked_1h          an unrestricted account whose earliest pause instant (billing.pause_at) is 90 minutes
--                            past, 30 minutes after it may first apply plus an hour, while billing.intake_drained
--                            does not hold at it.
--  action_overdue_1h         an account whose next_action_at is more than an hour past.
--  link_unbilled             a vehicle linked at a decided boundary of a billable period priced above 0 (its start, or
--                            a mark at which the tenant was active) with no line for that period. Boundaries on the
--                            last 7 days, or of a period decided in them; an older one cannot be billed now anyway.
--  receipt_unverified_1h     a receipt unverified, and received more than an hour ago.
--  mpesa_unreconciled_48h    a Nairobi day with M-Pesa receipts, ended more than 48 hours ago, with no reconciliation.
--  approval_pending_1d       a request pending for more than a day.
--  solo_over_bound_1d        a staff member's movements applied with no other approver, for one tenant on one Nairobi
--                            day (today or yesterday, so a late evening is still seen), above flag_bound_cents.
--  solo_over_bound_7d        a staff member's such movements over the last 7 days, all tenants, above 4 times it.
--  cut_credit_mismatch       an invoice whose period_cut notes differ from section 3.6's floor over its lines for a
--                            cut period, capped at its total less the notes written before the cut.
--  issued_past_due           an invoice issued in the last 7 days after its own due date.
--  skip_short_2d             a skip of at most 2 days, after a billable period and followed by another, ended in the
--                            last 7 days.
--  price_below_terms_7d      a tenant price set in the last 7 days below its package's terms price in force at its
--                            from_at (the user's decision: a cut stays solo and only shows here).
--  price_below_terms_1h      the same, set in the last hour.
--  invoice_extended_7d       an invoice whose due date staff moved later in the last 7 days, by the stamp its guard
--                            keeps (the user's decision: invoice_extend only shows here). Twice in 7 days counts once.
--  invoice_extended_1h       the same, moved in the last hour.
--  paybill_advertised_7d     a change to the paybill that billing SMS name, advertised or withdrawn, in the last 7
--                            days: each core.collection_shortcode_advertised audit event, written as the change applies
--                            (SEC-39). An ask has its own event and does not count.
--  paybill_advertised_1h     the same, in the last hour.
--  terms_lowered_7d          a package's terms set in the last 7 days whose daily price, its price over its period
--                            days, is below the terms in force just before their from_at: a cut, or the same price
--                            over a longer period. A new package's first terms count whatever their price, since they
--                            have nothing before them and the package can carry any keys. The seed's terms never
--                            count. (The user's decision on SEC-41: lowering a price stays solo and only shows here.)
--  terms_lowered_1h          the same, set in the last hour.
--  features_added_7d         a key added to a package in the last 7 days: each billing.package_feature_set audit event
--                            with "on": true, written only when the key was not there. An addition applies at once to
--                            every tenant on the package, so it lowers the price of that key. A removal does not count,
--                            and the seed's keys have no event. (Alert only, as for terms_lowered_7d.)
--  features_added_1h         the same, in the last hour.
--  The five _1h rows exist because an alert is these levers' only control: ops pages on paybill_advertised_1h,
--  notifies on the other four and shows the _7d rows on the dashboard, since a 7-day count stays flat when a new
--  change lands as an old one leaves its window.
--  statement_unmatched_1h    a paying statement line (billing.statement_pays) pulled more than an hour ago with no
--                            collection payment of its TransID: a confirmation that never arrived. It reads only
--                            the lines not yet matched (statement_lines_unmatched), and checks each again.
--  statement_conflict        a statement line a later pull disagreed with, in the last 7 days.
--  statement_pull_late_30m   a paybill billing.pull_window lists whose pulled-through mark (with none, its listing) is
--                            more than 30 minutes old: the Pull loop has stalled, so no M-Pesa receipt is verified.
--                            0 while verify_mpesa is off, and measured from no earlier than its last switch on (the
--                            billing.verify_mpesa_set audit, old false and new true), so stale marks get their 30
--                            minutes. Ops pages on it.
--  receipt_off_over_ceiling_7d  an M-Pesa receipt made active while verification was off (verified_by off) for more
--                            than a confirmation can claim, in the last 7 days. 50,000,000 cents is the adapter's
--                            default ceiling, so only a staff entry gets there, and only the statement proves it.
--                            Finance checks each against the portal statement. The predicate is
--                            receipts_off_over_ceiling's, word for word.
--  receipt_off_over_ceiling_1h  the same, in the last hour. Alert only, as for the five _1h rows above: ops notifies
--                            on this row and shows the _7d row on the dashboard.
create or replace function billing.job_invariants()
returns table(check_name text, failing integer)
language plpgsql stable
security definer set search_path = pg_catalog
as $$
declare
    v_now constant timestamptz := now();
    v_today constant date := billing.day_of(now());
    s billing.settings;
    v_count integer;
    v_count_1h integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into s from billing.settings;

    select count(*) into v_count
    from (select a.tenant_id from billing.accounts a
          where coalesce(a.next_mark_on, a.next_starts_on) <= billing.day_of(v_now - interval '6 hours')
          union all
          select t.id from tenancy.tenants t
          where s.billing_from <= v_now - interval '6 hours'
            and not exists (select 1 from billing.accounts a where a.tenant_id = t.id)
            and exists (select 1 from fleet.vehicle_devices vd
                        where vd.tenant_id = t.id and vd.effective_from <= v_now - interval '6 hours')) u;
    return query select 'undecided_after_0600'::text, v_count;

    select count(*) into v_count
    from (select g.tenant_id
          from (select q.tenant_id, q.starts_on,
                       lag(q.ends_on) over (partition by q.tenant_id order by q.starts_on) as prev_end
                from billing.periods q) g
          where g.starts_on <> g.prev_end
          union
          select a.tenant_id
          from billing.accounts a
          left join billing.periods p on p.tenant_id = a.tenant_id and p.ends_on = a.next_starts_on
          where (select max(q.ends_on) from billing.periods q where q.tenant_id = a.tenant_id) <> a.next_starts_on
             or case when p.kind = 'billable' then
                     a.block_from is null
                     or a.block_from < p.starts_on
                     or (a.block_from - p.starts_on) % p.mark_days <> 0
                     or (a.block_from - p.starts_on) / p.mark_days > greatest(p.period_days / p.mark_days - 1, 0)
                     or billing.day_start(a.block_from) > v_now
                     or (a.block_from > p.starts_on
                         and tenancy.status_at(a.tenant_id, billing.day_start(a.block_from)) is distinct from 'active')
                     or (a.next_mark_on - p.starts_on) % p.mark_days <> 0
                     or (a.next_mark_on - p.starts_on) / p.mark_days > p.period_days / p.mark_days - 1
                     or exists (select 1
                                from generate_series(1, p.period_days / p.mark_days - 1) k(n)
                                cross join lateral (select p.starts_on + k.n * p.mark_days as on_day) m
                                where m.on_day > a.block_from and m.on_day < coalesce(a.next_mark_on, p.ends_on)
                                  and (billing.day_start(m.on_day) > v_now
                                       or tenancy.status_at(a.tenant_id, billing.day_start(m.on_day)) = 'active'))
                 else a.block_from is not null or a.next_mark_on is not null end) u;
    return query select 'period_chain_broken'::text, v_count;

    select count(*) into v_count
    from billing.invoices i
    left join (select l.invoice_id, sum(l.amount_cents) as cents from billing.allocations l group by l.invoice_id) x
      on x.invoice_id = i.id
    where i.paid_cents <> coalesce(x.cents, 0);
    return query select 'paid_mismatch'::text, v_count;

    select count(*) into v_count
    from billing.invoices i
    left join (select l.invoice_id, sum(l.amount_cents) as cents from billing.invoice_lines l group by l.invoice_id) x
      on x.invoice_id = i.id
    where i.total_cents <> coalesce(x.cents, 0);
    return query select 'net_mismatch'::text, v_count;

    select count(*) into v_count
    from billing.receipts r
    left join (select l.receipt_id, sum(l.amount_cents) as cents from billing.allocations l group by l.receipt_id) x
      on x.receipt_id = r.id
    left join (select f.receipt_id, sum(f.amount_cents) as cents from billing.refunds f
               where f.state in ('pending', 'applied') group by f.receipt_id) y
      on y.receipt_id = r.id
    where r.allocated_cents <> coalesce(x.cents, 0)
       or r.refunded_cents <> coalesce(y.cents, 0)
       or coalesce(x.cents, 0) + coalesce(y.cents, 0) > r.amount_cents;
    return query select 'receipt_overallocated'::text, v_count;

    select count(distinct x.receipt_id) into v_count
    from (select l.receipt_id, l.tenant_id, sum(l.amount_cents) as net
          from billing.allocations l group by l.receipt_id, l.invoice_id, l.tenant_id) x
    join billing.receipts r on r.id = x.receipt_id
    where x.net < 0 or (x.net <> 0 and (r.state <> 'active' or r.tenant_id is distinct from x.tenant_id));
    return query select 'allocation_misplaced'::text, v_count;

    select count(*) into v_count
    from billing.receipts r
    where r.state = 'held' and r.received_at < v_now - interval '1 day';
    return query select 'receipt_held_1d'::text, v_count;

    select count(*) into v_count
    from payments.payments p
    where p.state = 'collection' and p.created_at < v_now - interval '5 minutes'
      and not exists (select 1 from billing.receipts r where r.payment_id = p.id);
    return query select 'collection_unreceipted_5m'::text, v_count;

    select count(*) into v_count
    from payments.payments p
    left join billing.receipts r on r.payment_id = p.id
    where p.state = 'collection'
      and exists (select 1 from payments.inbox i
                  where i.trans_id = p.trans_id and i.status = 'accepted' and i.id is distinct from p.inbox_id
                    and (i.parsed -> 'amount_cents' is distinct from to_jsonb(p.amount_cents)
                         or i.parsed -> 'shortcode' is distinct from to_jsonb(p.shortcode))
                    and (r.id is null or r.state in ('pending', 'unverified', 'held')
                         or i.received_at >= v_now - interval '7 days'));
    return query select 'collection_duplicate_mismatch'::text, v_count;

    select (select count(*) from billing.account_errors) + (select count(*) from billing.intake_errors)
    into v_count;
    return query select 'set_aside'::text, v_count;

    with due as materialized (
        select x.tenant_id, x.at
        from (select i.tenant_id, billing.pause_at(min(i.clock_on)) as at
              from billing.invoices i
              where i.status = 'open'
              group by i.tenant_id) x
        join billing.accounts a on a.tenant_id = x.tenant_id
        where a.restricted_since is null
          and x.at + interval '90 minutes' <= v_now)
    select count(*) into v_count
    from due
    where not billing.intake_drained(due.tenant_id, due.at);
    return query select 'pause_blocked_1h'::text, v_count;

    select count(*) into v_count
    from billing.accounts a
    where a.next_action_at < v_now - interval '1 hour';
    return query select 'action_overdue_1h'::text, v_count;

    select count(distinct (p.id, vd.vehicle_id)) into v_count
    from billing.periods p
    join billing.accounts a on a.tenant_id = p.tenant_id
    cross join lateral (select p.starts_on as on_day
                        union all
                        select p.starts_on + k.n * p.mark_days
                        from generate_series(1, p.period_days / p.mark_days - 1) k(n)
                        where p.starts_on + k.n * p.mark_days < p.ends_on) b
    cross join lateral (select billing.day_start(b.on_day) as at) t
    join fleet.vehicle_devices vd on vd.tenant_id = p.tenant_id and vd.effective_from <= t.at
                                 and (vd.effective_to is null or vd.effective_to > t.at)
    where p.kind = 'billable' and p.unit_price_cents > 0
      and (p.ends_on > v_today - 7 or p.decided_at >= v_now - interval '7 days')
      and (b.on_day >= v_today - 7 or p.decided_at >= v_now - interval '7 days')
      and (b.on_day = p.starts_on
           or ((p.ends_on <> a.next_starts_on or b.on_day < coalesce(a.next_mark_on, a.next_starts_on))
               and t.at + s.issue_settle <= v_now
               and tenancy.status_at(p.tenant_id, t.at) = 'active'))
      and not exists (select 1 from billing.invoice_lines l where l.period_id = p.id and l.vehicle_id = vd.vehicle_id);
    return query select 'link_unbilled'::text, v_count;

    select count(*) into v_count
    from billing.receipts r
    where r.state = 'unverified' and r.received_at < v_now - interval '1 hour';
    return query select 'receipt_unverified_1h'::text, v_count;

    -- Each step compares paid_at itself: under forced RLS a day_of(paid_at) comparison cannot be an index condition.
    with recursive d(on_day) as (
        select billing.day_of(min(r.paid_at)) from billing.receipts r where r.method = 'mpesa'
        union all
        select (select billing.day_of(min(r.paid_at)) from billing.receipts r
                where r.method = 'mpesa' and r.paid_at >= billing.day_start(d.on_day + 1))
        from d
        where d.on_day is not null
    )
    select count(*) into v_count
    from d
    where d.on_day <= billing.day_of(v_now - interval '48 hours') - 1
      and not exists (select 1 from billing.reconciliations c where c.day = d.on_day);
    return query select 'mpesa_unreconciled_48h'::text, v_count;

    select count(*) into v_count
    from billing.approvals p
    where p.state = 'pending' and p.requested_at < v_now - interval '1 day';
    return query select 'approval_pending_1d'::text, v_count;

    select count(*) into v_count
    from (select 1 from billing.approvals p
          where p.needed = 0 and p.state = 'applied' and p.requested_at >= billing.day_start(v_today - 1)
          group by p.requested_by, p.tenant_id, billing.day_of(p.requested_at)
          having sum(p.amount_cents) > s.flag_bound_cents) g;
    return query select 'solo_over_bound_1d'::text, v_count;

    select count(*) into v_count
    from (select 1 from billing.approvals p
          where p.needed = 0 and p.state = 'applied' and p.requested_at > v_now - interval '7 days'
          group by p.requested_by
          having sum(p.amount_cents) > 4 * s.flag_bound_cents) g;
    return query select 'solo_over_bound_7d'::text, v_count;

    select count(*) into v_count
    from (select l.invoice_id,
                 sum(l.amount_cents * (p.starts_on + p.period_days - p.ends_on) / (l.to_on - l.from_on)) as cents
          from billing.periods p
          join billing.invoice_lines l on l.period_id = p.id and l.to_on > p.ends_on
          where p.cut_reason is not null
          group by l.invoice_id) e
    full join (select n.invoice_id, sum(n.amount_cents) as cents, min(n.created_at) as at
               from billing.credit_notes n
               where n.reason = 'period_cut'
               group by n.invoice_id) c
      on c.invoice_id = e.invoice_id
    join billing.invoices i on i.id = coalesce(e.invoice_id, c.invoice_id)
    where coalesce(c.cents, 0)
          <> greatest(least(coalesce(e.cents, 0),
                            i.total_cents - (select coalesce(sum(o.amount_cents), 0) from billing.credit_notes o
                                             where o.invoice_id = i.id and o.reason <> 'period_cut'
                                               and o.created_at < coalesce(c.at, 'infinity'))), 0);
    return query select 'cut_credit_mismatch'::text, v_count;

    select count(*) into v_count
    from billing.invoices i
    where i.issued_at >= v_now - interval '7 days' and i.clock_on > i.due_on;
    return query select 'issued_past_due'::text, v_count;

    select count(*) into v_count
    from billing.periods k
    join billing.periods b on b.tenant_id = k.tenant_id and b.ends_on = k.starts_on and b.kind = 'billable'
    where k.kind = 'skipped' and k.ends_on - k.starts_on <= 2 and k.ends_on >= v_today - 7
      and exists (select 1 from billing.periods n where n.tenant_id = k.tenant_id and n.starts_on = k.ends_on);
    return query select 'skip_short_2d'::text, v_count;

    select count(*), count(*) filter (where tp.set_at > v_now - interval '1 hour') into v_count, v_count_1h
    from billing.tenant_prices tp
    cross join lateral (select t.price_cents from billing.package_terms t
                        where t.package_code = tp.package_code and t.from_at <= tp.from_at
                        order by t.from_at desc
                        limit 1) k
    where tp.set_at > v_now - interval '7 days' and tp.price_cents < k.price_cents;
    return query select 'price_below_terms_7d'::text, v_count;
    return query select 'price_below_terms_1h'::text, v_count_1h;

    select count(*), count(*) filter (where i.last_extended_at > v_now - interval '1 hour') into v_count, v_count_1h
    from billing.invoices i
    where i.last_extended_at > v_now - interval '7 days';
    return query select 'invoice_extended_7d'::text, v_count;
    return query select 'invoice_extended_1h'::text, v_count_1h;

    select count(*), count(*) filter (where g.at > v_now - interval '1 hour') into v_count, v_count_1h
    from audit.log g
    where g.what = 'core.collection_shortcode_advertised' and g.at > v_now - interval '7 days';
    return query select 'paybill_advertised_7d'::text, v_count;
    return query select 'paybill_advertised_1h'::text, v_count_1h;

    select count(*), count(*) filter (where n.set_at > v_now - interval '1 hour') into v_count, v_count_1h
    from billing.package_terms n
    left join lateral (select o.price_cents, o.period_days from billing.package_terms o
                       where o.package_code = n.package_code and o.from_at < n.from_at
                       order by o.from_at desc
                       limit 1) o on true
    where n.set_at > v_now - interval '7 days' and n.set_by is not null
      and (o.price_cents is null
           or n.price_cents::bigint * o.period_days < o.price_cents::bigint * n.period_days);
    return query select 'terms_lowered_7d'::text, v_count;
    return query select 'terms_lowered_1h'::text, v_count_1h;

    select count(*), count(*) filter (where g.at > v_now - interval '1 hour') into v_count, v_count_1h
    from audit.log g
    where g.what = 'billing.package_feature_set' and g.at > v_now - interval '7 days' and g.meta @> '{"on": true}';
    return query select 'features_added_7d'::text, v_count;
    return query select 'features_added_1h'::text, v_count_1h;

    select count(*) into v_count
    from billing.statement_lines sl
    where sl.payment_id is null and sl.pulled_at < v_now - interval '1 hour' and billing.statement_pays(sl.kind)
      and not exists (select 1 from payments.payments p
                      where p.trans_id = sl.trans_id and p.state in ('collection', 'reversed'));
    return query select 'statement_unmatched_1h'::text, v_count;

    select count(*) into v_count
    from billing.statement_lines sl
    where sl.conflict_at > v_now - interval '7 days';
    return query select 'statement_conflict'::text, v_count;

    select count(*) into v_count
    from core.collection_shortcodes c
    left join billing.statement_pulls m on m.shortcode = c.shortcode
    where coalesce(s.verify_mpesa, true)
      and c.kind = 'paybill' and (c.retired_at is null or c.retired_at > v_now - interval '48 hours')
      and greatest(coalesce(m.through_at, c.added_at),
                   (select max(g.at) from audit.log g
                    where g.what = 'billing.verify_mpesa_set' and g.meta @> '{"old": false, "new": true}'))
          < v_now - interval '30 minutes';
    return query select 'statement_pull_late_30m'::text, v_count;

    select count(*), count(*) filter (where r.verified_at > v_now - interval '1 hour') into v_count, v_count_1h
    from billing.receipts r
    where r.verified_by = 'off' and r.amount_cents > 50000000 and r.verified_at > v_now - interval '7 days';
    return query select 'receipt_off_over_ceiling_7d'::text, v_count;
    return query select 'receipt_off_over_ceiling_1h'::text, v_count_1h;
end $$;
