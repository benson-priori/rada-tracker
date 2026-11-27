-- tenancy.membership_t: what tenancy.assert_member returns. vehicle_scope null means every vehicle; role
-- support_grant marks a staff actor reading under an active support grant. Append-only.
do $$ begin
    create type tenancy.membership_t as (
        tenant_id uuid,
        role text,
        vehicle_scope text[]
    );
exception when duplicate_object then null; end $$;

-- tenancy.tenant_t: a tenant with its current owner.
do $$ begin
    create type tenancy.tenant_t as (
        id uuid,
        kind text,
        name text,
        status text,
        owner_user_id uuid,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;
do $$ begin
    alter type tenancy.tenant_t add attribute owner_name text;
exception when duplicate_column then null; end $$;
do $$ begin
    alter type tenancy.tenant_t add attribute owner_phone text;
exception when duplicate_column then null; end $$;

-- tenancy.member_t: an active member as listed to the team.
do $$ begin
    create type tenancy.member_t as (
        tenant_id uuid,
        user_id uuid,
        role text,
        vehicle_scope text[],
        name text,
        phone text,
        since timestamptz
    );
exception when duplicate_object then null; end $$;

-- tenancy.invite_t: an open invite (never the token hash).
do $$ begin
    create type tenancy.invite_t as (
        id uuid,
        tenant_id uuid,
        phone text,
        role text,
        vehicle_scope text[],
        invited_by uuid,
        expires_at timestamptz,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

-- tenancy.transfer_t: an ownership transfer and its progress.
do $$ begin
    create type tenancy.transfer_t as (
        id uuid,
        tenant_id uuid,
        from_user uuid,
        to_user uuid,
        status text,
        started_at timestamptz,
        accepted_at timestamptz,
        confirmed_by uuid,
        confirmed_at timestamptz,
        completed_at timestamptz,
        expires_at timestamptz
    );
exception when duplicate_object then null; end $$;
-- Display fields for the transfer list, added append-only (guarded so a re-run is a no-op): whether an open
-- transfer has passed its expiry, the tenant's name, and the two parties' names and phones. transfer_row fills
-- them in full; masking the phones by audience is the API's job, so the backend always sees both.
do $$ begin alter type tenancy.transfer_t add attribute expired boolean;
exception when duplicate_column then null; end $$;
do $$ begin alter type tenancy.transfer_t add attribute fleet_name text;
exception when duplicate_column then null; end $$;
do $$ begin alter type tenancy.transfer_t add attribute from_name text;
exception when duplicate_column then null; end $$;
do $$ begin alter type tenancy.transfer_t add attribute from_phone text;
exception when duplicate_column then null; end $$;
do $$ begin alter type tenancy.transfer_t add attribute to_name text;
exception when duplicate_column then null; end $$;
do $$ begin alter type tenancy.transfer_t add attribute to_phone text;
exception when duplicate_column then null; end $$;
