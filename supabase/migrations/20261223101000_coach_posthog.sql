-- A copy of the events for PostHog (2026-12-23): the worker sends every event of a learner to PostHog Cloud once, under
-- a random id that says nothing about him. This migration only adds columns and indexes, so the code running when it is
-- applied reads and writes as before: a new learner gets his analytics_id, and a new event its null, by default.

-- analytics_id names him in PostHog and is used for nothing else. It is the only link between his events there and him,
-- and it goes with his row when he deletes his data. Each learner gets a value of his own, so Postgres rewrites the
-- table once under an exclusive lock: a moment on a table of a few hundred rows.
alter table coach.learner add column analytics_id uuid not null default gen_random_uuid();

-- forwarded_at is when PostHog took the event, null while it waits. Events are found by this mark and never by "id
-- greater than the last one sent": a transaction may commit a smaller id after a larger one was sent. An event of no
-- learner is never sent and stays out of the index of the waiting ones.
alter table coach.event add column forwarded_at timestamptz;
create index event_to_forward on coach.event (id) where forwarded_at is null and learner_id is not null;

-- Deleting a learner deletes his events, and his taps make this the largest table: found by index, not by reading it all.
create index event_learner on coach.event (learner_id);

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
