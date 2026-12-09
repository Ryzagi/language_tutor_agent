-- A theme's writer notes (plan 3A, Task 3): what an exercise on the theme tests and the mistakes Russian speakers make
-- there, drafted by the AI before it writes exercises, and the audit's doubts about them. Both are null until written;
-- notes_at is when the notes or their doubts were last written. A content load leaves all three as they are.
alter table coach.theme
  add column notes jsonb,
  add column doubts jsonb,
  add column notes_at timestamptz;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
