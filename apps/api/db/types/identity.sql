-- identity.actor_t: the resolved principal returned by identity.session_get_actor. Append-only: week 2 added the
-- session attributes with alter type ... add attribute, guarded so a re-run is a no-op.
do $$ begin
    create type identity.actor_t as (
        user_id uuid,
        kind text,
        staff_role text,
        memberships jsonb,
        stepped_up boolean
    );
exception when duplicate_object then null; end $$;
do $$ begin
    alter type identity.actor_t add attribute session_id uuid;
exception when duplicate_column then null; end $$;
do $$ begin
    alter type identity.actor_t add attribute stepped_up_until timestamptz;
exception when duplicate_column then null; end $$;
do $$ begin
    alter type identity.actor_t add attribute cooling_until timestamptz;
exception when duplicate_column then null; end $$;
do $$ begin
    alter type identity.actor_t add attribute device_id uuid;
exception when duplicate_column then null; end $$;
do $$ begin
    alter type identity.actor_t add attribute session_kind text;
exception when duplicate_column then null; end $$;

-- identity.session_t: one live session as shown to its owner (never a hash).
do $$ begin
    create type identity.session_t as (
        session_id uuid,
        kind text,
        device_id uuid,
        device_name text,
        created_at timestamptz,
        last_seen timestamptz,
        trusted_until timestamptz,
        user_agent text
    );
exception when duplicate_object then null; end $$;

-- identity.user_t: a user as shown to staff or to itself (never a hash or secret).
do $$ begin
    create type identity.user_t as (
        id uuid,
        kind text,
        phone text,
        email text,
        name text,
        role text,
        status text,
        cooling_until timestamptz,
        has_password boolean,
        has_totp boolean,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

-- identity.device_t: a registered mobile device (never the secret hash).
do $$ begin
    create type identity.device_t as (
        device_id uuid,
        user_id uuid,
        name text,
        platform text,
        status text,
        created_at timestamptz,
        approved_at timestamptz
    );
exception when duplicate_object then null; end $$;
do $$ begin
    alter type identity.user_t add attribute roles text[];
exception when duplicate_column then null; end $$;
do $$ begin
    alter type identity.actor_t add attribute roles text[];
exception when duplicate_column then null; end $$;
