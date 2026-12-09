-- The content pipeline's memory (plan 3A, Task 12): the orders of each run and the attempts at them, what every AI
-- call cost, and the re-checks of stored exercises. An exercise's origin says who stored it: 'load' for a content
-- load, 'pipeline' for an exercise the pipeline wrote and accepted; a load reads, replaces and hides only its own.
-- The new column's default is a constant, so adding it rewrites no row: every exercise stored so far is a load's.
alter table coach.exercise add column origin text not null default 'load';   -- 'load' or 'pipeline'

create table coach.write_order (
  id          bigint generated always as identity primary key,
  run         text not null,
  theme_id    text not null references coach.theme,
  kind        text not null,
  interest    text not null,
  options     smallint not null,
  mistakes    text[] not null,
  contrast    boolean not null,
  status      text not null default 'open',          -- 'open', 'done' or 'flagged'
  exercise_id bigint references coach.exercise,
  created_at  timestamptz not null
);
create index write_order_run on coach.write_order (run, id);

create table coach.write_attempt (
  order_id bigint not null references coach.write_order on delete cascade,
  number   smallint not null,
  draft    jsonb,
  faults   text[] not null,
  verdicts jsonb not null,                            -- [{check, passed, detail}]
  accepted boolean not null,
  at       timestamptz not null,
  primary key (order_id, number)
);

create table coach.ai_spend (
  id            bigint generated always as identity primary key,
  run           text not null,
  step          text not null,
  model         text not null,
  input_tokens  int not null,
  cached_tokens int not null,
  output_tokens int not null,
  cost_usd      numeric(12, 6) not null,
  at            timestamptz not null
);
create index ai_spend_run on coach.ai_spend (run);

create table coach.recheck (
  id          bigint generated always as identity primary key,
  exercise_id bigint not null references coach.exercise,
  model       text not null,
  kind        text not null,                          -- 'solve'
  passed      boolean not null,
  detail      text not null,
  at          timestamptz not null
);

alter table coach.write_order enable row level security;
alter table coach.write_attempt enable row level security;
alter table coach.ai_spend enable row level security;
alter table coach.recheck enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
