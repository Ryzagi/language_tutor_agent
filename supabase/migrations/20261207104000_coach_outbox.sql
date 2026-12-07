-- The outbox: the worker writes notifications here and the web process sends them (§20).
create table coach.outbox (
  id          bigint generated always as identity primary key,
  learner_id  bigint not null references coach.learner on delete cascade,
  kind        text not null,                     -- 'question', 'notice', 'reminder'
  priority    smallint not null,                 -- 1 question, 2 notice, 3 reminder
  payload     jsonb not null,                    -- the sends, in order
  learner_day int not null,
  serial      int,                               -- the sent serial, for kind 'question'
  due_at      timestamptz not null,
  expires_at  timestamptz not null,              -- his next boundary when it was enqueued
  claimed_at  timestamptz,
  sent_at     timestamptz,
  attempts    int not null default 0,
  last_error  text
);
create index outbox_due on coach.outbox (priority, due_at, id) where sent_at is null;
create index outbox_serial on coach.outbox (learner_id, serial) where sent_at is null;
alter table coach.outbox enable row level security;
revoke all on table coach.outbox from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
