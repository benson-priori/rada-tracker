-- core.events retention needs a cheap time boundary; BRIN fits an append-only table with increasing created_at.
create index events_created_brin on core.events using brin(created_at);
