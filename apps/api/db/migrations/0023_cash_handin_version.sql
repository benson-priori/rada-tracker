-- A cash hand-in is a money row two people can edit (the owner and a manager, from two phones), so it carries a
-- version: a correction states the version it read, and a stale one is refused instead of silently replacing
-- the other person's figure. Every row that exists today is version 1.
alter table payments.cash_handins add column version integer not null default 1 check (version >= 1);
