-- Own topics (2026-12-10): each night the pipeline writes exercises for the topics learners typed themselves. This
-- migration only adds: three new tables and two indexes on existing tables. No column of an existing table changes, so
-- the code running when it is applied reads and writes as before.

-- An own topic, shared by every learner whose typed topic has the same normal form. key is 'own-' and 16 hex digits of
-- the normal form's SHA-256, and is the interest of the exercises and orders written for it; norm is the normal form;
-- text is the cleaned spelling the prompts quote. The screening sets verdict, medical, reason, run and screened_at
-- once, before the topic's first order.
create table coach.topic (
  key         text primary key,
  norm        text not null unique,
  text        text not null,
  verdict     text,                                  -- null until screened, then 'ok' or 'rejected'
  medical     boolean not null default false,
  reason      text,
  run         text,
  created_at  timestamptz not null,
  screened_at timestamptz
);

-- A learner was told once that his topic was rejected: the "told once" record. Deleting the learner deletes it.
create table coach.topic_notice (
  learner_id bigint not null references coach.learner on delete cascade,
  topic_key  text not null references coach.topic,
  at         timestamptz not null,
  primary key (learner_id, topic_key)
);

-- A night's writing run, named 'night-YYYYMMDD' after its UTC date. The process that holds the lease (lease_until is
-- later than now) writes; ended is null while it runs.
create table coach.night_run (
  run          text primary key,
  limit_tokens int not null,
  started_at   timestamptz not null,
  lease_until  timestamptz not null,
  ended        text,                                 -- 'finished', 'budget', 'quota', 'late' or 'error'
  ended_at     timestamptz,
  report       jsonb
);

-- The orders and the live exercises of one (interest, theme) pair, which the night deals orders to.
create index write_order_interest_theme on coach.write_order (interest, theme_id);
create index exercise_interest_theme on coach.exercise (interest, theme_id) where status = 'live';

alter table coach.topic enable row level security;
alter table coach.topic_notice enable row level security;
alter table coach.night_run enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
