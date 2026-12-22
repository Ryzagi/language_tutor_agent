-- The weekly note (2026-12-22): on Sunday evening the worker sends each active learner a short note about his own week.
-- weekly_note_at is when his last note was queued, so a week brings one note however often the worker restarts;
-- weekly_note is false once he turned the note off in his profile. The first is nullable and the second has a constant
-- default, so adding them rewrites no row, the code before them runs on unchanged, and every learner stored so far has
-- the note on.
alter table coach.learner
  add column weekly_note_at timestamptz,
  add column weekly_note    boolean not null default true;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
