-- Placement runs: one row per placement test he starts (plan 2, Task 21).
create table coach.placement_run (
  id           bigint generated always as identity primary key,
  learner_id   bigint not null references coach.learner on delete cascade,
  kind         text not null,                    -- 'first' or 'retake'
  state        jsonb not null,                   -- placement codec
  open_item    text,
  started_at   timestamptz not null,
  finished_at  timestamptz,
  result_level smallint
);
create unique index placement_run_open on coach.placement_run (learner_id) where finished_at is null;
alter table coach.placement_run enable row level security;
revoke all on coach.placement_run from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
