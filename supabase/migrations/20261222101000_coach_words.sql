-- My words (2026-12-22): the word to remember that an exercise carries joins a list of the learner's own, which he
-- reviews as flashcards at growing intervals. This migration only adds one table and its indexes, so the code running
-- when it is applied reads and writes as before.

-- A learner's word: word is the English part of the exercise's gloss and translation the Russian one. A word is his
-- once, whatever its capitals (word_learner_word). stage counts the «I know it» answers in a row. due_day is the
-- learner-day (coach.learner.day, which opens at his daily time) from which it is due; every review moves it on, so a
-- word and its due_day name one review. A learned word stays in the list and is never due again. exercise_id is null
-- once the exercise it came from is gone. Deleting the learner deletes his words.
create table coach.word (
  id          bigint generated always as identity primary key,
  learner_id  bigint not null references coach.learner on delete cascade,
  word        text not null,
  translation text not null,
  exercise_id bigint references coach.exercise on delete set null,
  added_at    timestamptz not null,
  stage       smallint not null default 0,
  due_day     int not null,
  reviewed_at timestamptz,                           -- null until its first review
  learned     boolean not null default false
);
create unique index word_learner_word on coach.word (learner_id, lower(word));
create index word_due on coach.word (learner_id, due_day) where not learned;
create index word_exercise on coach.word (exercise_id);

alter table coach.word enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
