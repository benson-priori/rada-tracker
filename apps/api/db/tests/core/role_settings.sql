-- Per-role limits set by rada/ops/migrate.py init_database, so one pathological query cannot hold a connection
-- and its locks indefinitely. These live on the roles, not on the client pool, because a process can undo its
-- own session setting but not a role default it has no privilege to change.
select plan(8);

select is((select setting from pg_roles r, unnest(r.rolconfig) as setting
           where r.rolname = 'rada_listener' and setting like 'statement_timeout=%'),
          'statement_timeout=2s', 'the listener gets 2 s per statement');
select is((select setting from pg_roles r, unnest(r.rolconfig) as setting
           where r.rolname = 'rada_api' and setting like 'statement_timeout=%'),
          'statement_timeout=5s', 'the api gets 5 s');
select is((select setting from pg_roles r, unnest(r.rolconfig) as setting
           where r.rolname = 'rada_worker' and setting like 'statement_timeout=%'),
          'statement_timeout=60s', 'the worker gets 60 s');
select is((select setting from pg_roles r, unnest(r.rolconfig) as setting
           where r.rolname = 'rada_api' and setting like 'idle_in_transaction_session_timeout=%'),
          'idle_in_transaction_session_timeout=30s', 'a leaked api transaction cannot pin a lock for long');
select is((select setting from pg_roles r, unnest(r.rolconfig) as setting
           where r.rolname = 'rada_worker' and setting like 'idle_in_transaction_session_timeout=%'),
          'idle_in_transaction_session_timeout=300s', 'the worker may hold a transaction longer');
select is((select count(*) from pg_roles r, unnest(r.rolconfig) as setting
           where r.rolname = 'rada_owner' and setting like 'statement_timeout=%'),
          0::bigint, 'rada_owner keeps no statement timeout, because migrations run long DDL');
select is((select count(*) from pg_roles where rolname like 'rada_%' and rolconfig is null and rolname <> 'rada_owner'),
          0::bigint, 'every process role carries its limits');

select is((select count(*) from pg_db_role_setting s
           join pg_database d on d.oid = s.setdatabase, unnest(s.setconfig) as setting
           where d.datname = current_database() and s.setrole = 0
             and setting = 'idle_in_transaction_session_timeout=5min'),
          1::bigint, 'any other session left idle in a transaction on this database is cut after 5 minutes');

select * from finish();
