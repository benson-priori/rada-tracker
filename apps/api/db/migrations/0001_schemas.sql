-- Module schemas. Tables are created by later migrations, owned by rada_owner.
-- Process roles (rada_listener, rada_api, rada_worker) get EXECUTE on procedures only (db/grants.sql).
create schema if not exists core;
create schema if not exists audit;
create schema if not exists identity;
create schema if not exists tenancy;
create schema if not exists devices;
create schema if not exists install;
create schema if not exists fleet;
create schema if not exists telemetry;
create schema if not exists trips;
create schema if not exists payments;
create schema if not exists alerts;
create schema if not exists billing;
create schema if not exists reports;

revoke all on schema public from public;
grant usage on schema core, audit, identity, tenancy, devices, install, fleet, telemetry, trips, payments, alerts, billing, reports
  to rada_listener, rada_api, rada_worker;

create extension if not exists pgcrypto;
