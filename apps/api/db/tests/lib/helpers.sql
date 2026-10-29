-- Test-only helpers loaded into schema tap of the test database (never into rada). Dynamic SQL is allowed here.
-- Fixture builders run with the caller's privileges: build fixtures as the superuser, then "set role" for assertions.
create schema if not exists tap;
create sequence if not exists tap.fixture_seq;

create or replace function tap.throws_hint(p_sql text, p_code text, p_hint text, p_desc text) returns text
language plpgsql as $$
declare v_code text; v_hint text;
begin
    begin
        execute p_sql;
    exception when others then
        get stacked diagnostics v_code = returned_sqlstate, v_hint = pg_exception_hint;
        if v_code = p_code and v_hint is not distinct from p_hint then
            return tap.ok(true, p_desc);
        end if;
        return tap.ok(false, p_desc) || chr(10) || '# expected ' || p_code || '/' || p_hint || ' got ' || v_code || '/' || coalesce(v_hint, '<null>');
    end;
    return tap.ok(false, p_desc) || chr(10) || '# no error raised';
end $$;

create or replace function tap.explain_text(p_sql text) returns text
language plpgsql as $$
declare v_line text; v_out text := '';
begin
    for v_line in execute 'explain (costs off) ' || p_sql loop
        v_out := v_out || v_line || chr(10);
    end loop;
    return v_out;
end $$;

create or replace function tap.mk_user(p_kind text, p_staff_role text default null) returns uuid
language plpgsql as $$
declare v_n bigint := nextval('tap.fixture_seq'); v_id uuid;
begin
    insert into identity.users(kind, phone, email, name, staff_role)
    values (p_kind,
            case when p_kind = 'staff' then null else '+2547' || lpad((v_n % 100000000)::text, 8, '0') end,
            case when p_kind = 'staff' then 'staff' || v_n || '@tap.invalid' else null end,
            'tap ' || p_kind || ' ' || v_n,
            case p_kind when 'staff' then coalesce(p_staff_role, 'ops')
                        when 'technician' then coalesce(p_staff_role, 'in_house') end)
    returning id into v_id;
    return v_id;
end $$;

create or replace function tap.hash(p_text text) returns text
language sql immutable as $$
    select encode(sha256(convert_to(p_text, 'UTF8')), 'hex')
$$;

create or replace function tap.phone_of(p_user uuid) returns text
language sql stable as $$
    select u.phone from identity.users u where u.id = p_user
$$;

create or replace function tap.mk_tenant(p_name text default null, p_kind text default 'sacco') returns uuid
language plpgsql as $$
declare v_id uuid;
begin
    insert into tenancy.tenants(kind, name) values (p_kind, coalesce(p_name, 'tap tenant ' || nextval('tap.fixture_seq')))
    returning id into v_id;
    return v_id;
end $$;

create or replace function tap.mk_member(p_tenant uuid, p_user uuid, p_role text, p_scope text[] default null) returns void
language plpgsql as $$
begin
    insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values (p_tenant, p_user, p_role, p_scope);
end $$;

create or replace function tap.luhn_imei(p_prefix14 text) returns text
language plpgsql as $$
declare v_d text;
begin
    foreach v_d in array array['0','1','2','3','4','5','6','7','8','9'] loop
        if devices.luhn_ok(p_prefix14 || v_d) then return p_prefix14 || v_d; end if;
    end loop;
    raise exception 'no check digit for %', p_prefix14;
end $$;

create or replace function tap.mk_device(p_imei text, p_tenant uuid default null, p_status text default null,
                                         p_plate text default null, p_model text default 'FMB140') returns text
language plpgsql as $$
begin
    insert into devices.devices(imei, model, status, tenant_id, plate)
    values (p_imei, p_model, coalesce(p_status, case when p_tenant is null then 'stock' else 'assigned' end), p_tenant, p_plate);
    return p_imei;
end $$;

create or replace function tap.rec(p_time timestamptz, p_lat double precision default -1.3, p_lon double precision default 36.8,
                                   p_io jsonb default '{}'::jsonb, p_speed integer default 0) returns jsonb
language sql immutable as $$
    select jsonb_build_object('time', to_char(p_time at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'),
                              'priority', 0, 'lon', p_lon, 'lat', p_lat, 'alt', 1650, 'angle', 0, 'sats', 9,
                              'speed', p_speed, 'event_io', 0, 'io', p_io)
$$;

grant usage on schema tap to public;
grant execute on all functions in schema tap to public;

-- For db/tests/lib/helpers.sql, after tap.mk_tenant. An open invoice through the real chain: the tenant's account
-- (opened at 2026-09-01 when it has none), one 30-day Standard period at the account's next start, and the invoice at
-- that boundary, due 7 days later and issued at p_issued_at. A test that needs another first boundary opens the
-- account itself first.
create or replace function tap.mk_invoice(p_tenant uuid, p_total_cents bigint default 180000,
                                          p_issued_at timestamptz default now()) returns uuid
language plpgsql as $$
declare
    v_start date;
    v_base text;
    v_period uuid;
    v_id uuid;
begin
    select a.next_starts_on into v_start from billing.accounts a where a.tenant_id = p_tenant;
    if v_start is null then
        v_start := date '2026-09-01';
        v_base := (10000 + nextval('tap.fixture_seq') % 90000)::text;
        insert into billing.accounts(tenant_id, account_no, next_starts_on)
        values (p_tenant, v_base || billing.damm_digit(v_base), v_start);
    end if;
    insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days,
                                period_days, mark_days, features)
    values (p_tenant, v_start, v_start + 30, 'billable', 'standard', 180000, 7, 30, 30, '{payments,alerts,reports}')
    returning id into v_period;
    update billing.accounts set next_starts_on = v_start + 30, block_from = v_start where tenant_id = p_tenant;
    insert into billing.invoices(tenant_id, period_id, boundary_on, number, issued_at, due_on, total_cents)
    values (p_tenant, v_period, v_start,
            'RD-' || to_char(v_start, 'YYYY') || '-' || lpad(nextval('billing.invoice_numbers')::text, 6, '0'),
            p_issued_at, v_start + 7, p_total_cents)
    returning id into v_id;
    return v_id;
end $$;

-- For db/tests/lib/helpers.sql. Makes p_shortcode the advertised paybill, as two people approving it would leave the
-- row (another advertised row is withdrawn first), or withdraws it. The asker and the approver are two owner users,
-- so they never count as staff approvers anywhere.
create or replace function tap.advertise(p_shortcode text, p_on boolean default true) returns void
language plpgsql as $$
begin
    update core.collection_shortcodes c
    set advertised = false, advertise_asked_by = null, advertise_asked_at = null, advertise_approved_by = null,
        advertised_at = null, version = c.version + 1
    where c.advertised and (c.shortcode = p_shortcode) = not p_on;
    if p_on then
        update core.collection_shortcodes c
        set advertised = true, advertise_asked_by = tap.mk_user('owner_user'), advertise_asked_at = now(),
            advertise_approved_by = tap.mk_user('owner_user'), advertised_at = now(), version = c.version + 1
        where c.shortcode = p_shortcode and not c.advertised;
    end if;
end $$;

-- A tenant on Premium from now, for tests of the procedures behind Premium's keys (learned_places,
-- remote_commands). With no billing account, billing.feature_enabled follows the newest choice, so one row is
-- enough. Once per tenant per test: a second choice at the same now() is the same primary key.
create or replace function tap.mk_premium(p_tenant uuid) returns void
language plpgsql as $$
begin
    insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
    values (p_tenant, now(), 'premium', 'other', billing.day_of(now()), tap.mk_user('staff', 'finance'));
end $$;

-- A staff user who counts as a person for a two-person rule (identity.staff_trusted): its trusted_from 73 hours
-- back, as if created three days ago. Returns the user, so `select tap.staff_trust(tap.mk_user(...)) as x \gset`
-- reads in one line. A later role change or reactivation restarts the clock, as in production.
create or replace function tap.staff_trust(p_user uuid) returns uuid
language plpgsql as $$
begin
    update identity.users u set trusted_from = now() - interval '73 hours' where u.id = p_user;
    if not found then
        raise exception 'tap.staff_trust: no user %', p_user;
    end if;
    return p_user;
end $$;
