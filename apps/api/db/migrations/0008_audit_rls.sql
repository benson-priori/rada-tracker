-- audit.log: row level security so a procedure running in one tenant's context can neither read nor write
-- another tenant's audit rows even if its own filter were wrong. Global rows (tenant null) stay insertable from
-- any context and readable only under bypass. Policy text lives in db/policies/audit.sql.
alter table audit.log enable row level security;
alter table audit.log force row level security;
