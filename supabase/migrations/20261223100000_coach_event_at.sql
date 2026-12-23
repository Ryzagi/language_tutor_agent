-- Events by kind and time (2026-12-23): every tap and command of a learner is now an event of kind 'tap', so
-- coach.event grows by a row per tap. The founder's report reads the events of one kind over two weeks, and the weekly
-- note reads one learner's passed themes: with this index neither reads the taps to find the others, and the taps of
-- older weeks are not read at all.
-- An index changes no row and no result, so the code before it runs on unchanged. Building it holds back writes to
-- coach.event for as long as it takes, which on the table's size today is a moment.
create index event_kind_at on coach.event (kind, at);

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
