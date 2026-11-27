-- tenancy.tenant_t carries the owner's name and phone; a tenant with no owner membership still lists, with nulls.
select plan(7);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset
update identity.users set name = 'Owen Ownerson' where id = :'owner'::uuid;
select phone as owner_phone from identity.users where id = :'owner'::uuid \gset
select tap.mk_tenant('OwnerFleet') as with_owner \gset
select tap.mk_tenant('OrphanFleet') as orphan \gset
select tap.mk_member(:'with_owner'::uuid, :'owner'::uuid, 'owner');

select set_config('app.bypass_rls', 'on', false);
select is((select owner_name from tenancy.tenant_row(:'with_owner'::uuid)), 'Owen Ownerson', 'tenant_row carries the owner name');
select is((select owner_phone from tenancy.tenant_row(:'with_owner'::uuid)), :'owner_phone', 'and the unmasked phone');
select is((select owner_user_id from tenancy.tenant_row(:'with_owner'::uuid)), :'owner'::uuid, 'and the owner id');
select is((select count(*) from tenancy.tenant_row(:'orphan'::uuid)), 1::bigint, 'a tenant with no owner membership still yields its row');
select ok((select owner_user_id is null and owner_name is null and owner_phone is null from tenancy.tenant_row(:'orphan'::uuid)),
          'with null owner fields');
select is((select count(*) from tenancy.tenants_list(:'ops', '{"q": "OrphanFleet"}')), 1::bigint, 'tenants_list lists the ownerless tenant without error');
select is((select owner_name from tenancy.tenants_list(:'ops', '{"q": "OwnerFleet"}')), 'Owen Ownerson', 'tenants_list shows the owner name');

select * from finish();
