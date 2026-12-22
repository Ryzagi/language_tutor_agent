-- A question to the coach (2026-12-22): under an explanation a learner may type one question about the exercise he has
-- just answered, and an AI answers it. This migration only adds one table; no existing table changes, so the code
-- running when it is applied reads and writes as before.

-- A row is made when he taps the button, in the state 'waiting': the bot waits for his text until 30 minutes after
-- opened_at, and he has at most one such row (cancelling deletes it, a new tap replaces it). His text makes it 'asked',
-- while the AI is asked; then it is 'answered', on topic or not, or 'failed'. An answered question counts toward the
-- questions of learner_day, his day when he asked. A question left 'asked' by a process that died counts for nobody.
-- The tokens are what its call was counted as; what it cost is in coach.ai_spend, which names no learner.
create table coach.ask (
  id            bigint generated always as identity primary key,
  learner_id    bigint not null references coach.learner on delete cascade,
  serial        int not null,                         -- the serial of the exercise in coach.sent
  exercise_id   bigint not null references coach.exercise,
  state         text not null default 'waiting',      -- 'waiting', 'asked', 'answered' or 'failed'
  opened_at     timestamptz not null,
  learner_day   int,                                  -- this and the next two: null while waiting
  asked_at      timestamptz,
  question      text,
  answer        text,                                 -- what the AI wrote; null unless it answered on topic
  on_topic      boolean,                              -- null unless answered
  input_tokens  int not null default 0,
  output_tokens int not null default 0
);
create unique index ask_waiting on coach.ask (learner_id) where state = 'waiting';
create index ask_learner_day on coach.ask (learner_id, learner_day);
create index ask_asked on coach.ask (asked_at) where state = 'asked';

alter table coach.ask enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
