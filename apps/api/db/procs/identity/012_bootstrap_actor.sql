-- identity.bootstrap_actor: the staff user migration 0004 seeds for radactl, a machine and never a person.
-- Callers: procedures only (billing's approval engine, which neither counts it as an approver nor takes its request
-- or its vote).
-- Returns: its id, the same one rada.devices.admin uses.
-- Invariants: the one place in SQL that names it.
create or replace function identity.bootstrap_actor()
returns uuid
language sql immutable parallel safe
set search_path = pg_catalog
as $$ select uuid '00000000-0000-4000-8000-000000000001' $$;
