-- The first questions before the settings (2026-12-29): what a learner past the start is still asked. first: his first
-- questions are under way; questions, time, zone: the setting he is asked now; null: nothing. The column is null for
-- everyone there is, so the code running when this is applied reads and writes as before.
alter table coach.learner add column setup_step text
  check (setup_step in ('first', 'questions', 'time', 'zone'));
