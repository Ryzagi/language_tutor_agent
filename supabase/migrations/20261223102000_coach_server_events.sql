-- Events of the server for PostHog (2026-12-23): an error of a process, a deleted account. Such an event has no learner,
-- so the index of the learners' waiting events leaves it out; this one finds it. Which kinds are sent is decided in the
-- code (coach.store.forward.SERVER_EVENTS): the founder's report marker, one row a week, is in the index and never sent.
-- An index changes no row and no result, so the code before it runs on unchanged. Building it holds back writes to
-- coach.event for as long as it takes, which on the table's size today is a moment.
create index event_to_forward_server on coach.event (id) where forwarded_at is null and learner_id is null;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
