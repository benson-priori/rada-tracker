-- audit.log is append-only for everyone, including the owner role.
select plan(3);
set role rada_owner;

select lives_ok($$select audit.record(null, null, 'tap', '{}')$$, 'owner can append');
select throws_ok($$update audit.log set what = 'x'$$, 'RD403', 'audit.log is append-only', 'update refused');
select throws_ok($$delete from audit.log$$, 'RD403', 'audit.log is append-only', 'delete refused');

reset role;
select * from finish();
