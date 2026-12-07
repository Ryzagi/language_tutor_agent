-- The pocket coach's core tables: learners, their notebooks, the engine-call log and events (plan 2, Task 9).
create schema coach;
revoke all on schema coach from public;
revoke all on schema coach from anon, authenticated, service_role;

create table coach.learner (
  id                bigint generated always as identity primary key,
  tg_user_id        bigint not null unique,
  chat_id           bigint not null,
  language_code     text,                         -- Telegram client language
  lang              text not null default 'en',   -- language he learns
  created_at        timestamptz not null,
  onboarding_step   text not null default 'greeting',
  onboarding_at     timestamptz,                  -- last onboarding interaction
  followup_sent     boolean not null default false,
  waiting_for       text,                         -- typed-text state: 'custom_interest' or null
  interests         text[] not null default '{}',
  custom_interest   text,
  interest_cursor   int not null default 0,
  declared_level    smallint,
  explain_lang      text not null default 'ru',
  english_offered   boolean not null default false,
  zone              text,
  local_time        time,
  next_boundary_at  timestamptz,
  day               int not null default 0,       -- mirror of notebook.day; 0 before the notebook exists
  notified_day      int not null default 0,       -- learner-day already handled for its first question
  notified_at       timestamptz,                  -- when that day's first question was produced
  day_card_day      int not null default 0,       -- written only after Telegram accepted the day card
  offer_day         int not null default 0,       -- written only after Telegram accepted an offer message
  reminder_day      int not null default 0,
  missed_notice_day int not null default 0,
  reports_day       int not null default 0,
  reports_count     int not null default 0,
  streak_note       jsonb,                        -- null, or {"broken": bool, "freeze_used": bool, "longest": int}
  quiet             boolean not null default false,
  blocked_at        timestamptz,
  last_placement_at timestamptz
);
create index learner_due on coach.learner (next_boundary_at) where blocked_at is null and not quiet;

create table coach.notebook (
  learner_id    bigint primary key references coach.learner on delete cascade,
  body          jsonb not null,
  codec_version int not null,
  map_version   int not null,
  updated_at    timestamptz not null
);

create table coach.engine_call (
  learner_id  bigint not null references coach.learner on delete cascade,
  seq         bigint not null,
  at          timestamptz not null,
  map_version int not null,
  name        text not null,
  args        jsonb not null,
  primary key (learner_id, seq)
);

create table coach.event (
  id         bigint generated always as identity primary key,
  learner_id bigint references coach.learner on delete cascade,
  at         timestamptz not null,
  kind       text not null,
  data       jsonb not null default '{}'
);

alter table coach.learner enable row level security;
alter table coach.notebook enable row level security;
alter table coach.engine_call enable row level security;
alter table coach.event enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
