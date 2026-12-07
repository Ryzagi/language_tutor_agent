-- Task 13: one row per exercise sent to a learner (§20), and his reports of faulty exercises (§14).
create table coach.sent (
  learner_id     bigint not null references coach.learner on delete cascade,
  serial         int not null,                   -- the engine request's serial
  exercise_id    bigint not null references coach.exercise,
  learner_day    int not null,
  purpose        text not null,
  request        jsonb not null,
  sent_at        timestamptz not null,
  message_id     bigint,                         -- null until Telegram accepted the message
  answered_at    timestamptz,
  option_index   smallint,                       -- null for "I don't know"
  outcome        text,
  late           boolean,
  counter_before smallint,                       -- null when the answer moved no counter
  counter_after  smallint,
  expired        boolean not null default false,
  primary key (learner_id, serial),
  unique (learner_id, exercise_id)
);
create index sent_exercise on coach.sent (exercise_id) where answered_at is not null;

create table coach.report (
  id           bigint generated always as identity primary key,
  learner_id   bigint not null references coach.learner on delete cascade,
  exercise_id  bigint not null references coach.exercise,
  option_index smallint,
  at           timestamptz not null,
  unique (learner_id, exercise_id)
);

alter table coach.sent enable row level security;
alter table coach.report enable row level security;
revoke all on coach.sent, coach.report from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
