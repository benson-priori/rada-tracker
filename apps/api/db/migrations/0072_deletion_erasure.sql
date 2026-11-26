-- Completing an account deletion erases the person's name, phone and email and disables the account, so a disabled
-- user may now have neither phone nor email. Everyone active still needs one of them to sign in.
-- dynamic-sql-reviewed-by: Benson Kimathi
do $$
declare
    v_name text;
begin
    select c.conname into strict v_name
    from pg_constraint c
    where c.conrelid = 'identity.users'::regclass and c.contype = 'c'
      and pg_get_constraintdef(c.oid) ilike '%phone IS NOT NULL%email IS NOT NULL%'
      and pg_get_constraintdef(c.oid) not ilike '%status%';
    execute format('alter table identity.users drop constraint %I', v_name);
end $$;
alter table identity.users add constraint users_reachable
    check (phone is not null or email is not null or status = 'disabled');
