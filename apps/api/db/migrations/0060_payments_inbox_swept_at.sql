-- The stuck-inbox sweeper's set-aside: when the sweeper cannot judge a stuck row (its judging raises, or its source
-- has no adapter), payments.inbox_sweep_failed stamps the row, and payments.inbox_stuck_list orders by that stamp
-- where there is one, so the rows that never get a verdict go round at the back and newer stuck payments are still
-- reached. Null means never set aside. The column is an annotation, not evidence: block_inbox_rewrite still guards
-- the raw bytes, the source and received_at.
alter table payments.inbox add column swept_at timestamptz;
