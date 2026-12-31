-- The phone app (2026-12-30). A learner may start in it, without Telegram: he then has neither a Telegram user nor a
-- chat, and nothing is ever sent to him there. This migration only loosens two columns and adds two tables, so the code
-- running when it is applied reads and writes as before: until the interface for the app is switched on, every learner
-- it makes has both numbers. tg_user_id stays unique; Postgres lets any number of rows hold null in it.
alter table coach.learner
  alter column tg_user_id drop not null,
  alter column chat_id drop not null;

-- A phone that is signed in. The token itself stays in the phone: only its sha256 is here, so whoever reads this table
-- can open nobody's lessons with it. used_at, device and version are written at most once a day or when the version
-- changes, since every request asks for its session. That of a learner of the bot ends once it is unused for half a year.
create table coach.app_session (
  token_hash bytea primary key,
  learner_id bigint not null references coach.learner on delete cascade,
  created_at timestamptz not null,
  used_at    timestamptz not null,
  device     text,                   -- ios or android; null: the request did not say
  version    text,                   -- the app's
  opened_at  timestamptz,            -- when it was last opened, written at most once an hour; null: not yet
  request    text,                   -- the last tap on a button, or answer to a question, that brought him something
  request_at timestamptz,
  brought    jsonb                   -- and what it brought, for when it comes again, its first answer lost on the way
);
create index app_session_learner on coach.app_session (learner_id);

-- The one-time code with which a learner of the bot lets a phone in. He has one at a time, a newer one takes the place
-- of the one before; it goes with its first use. It too is stored only as its sha256.
create table coach.login_code (
  code_hash  bytea primary key,
  learner_id bigint not null unique references coach.learner on delete cascade,
  expires_at timestamptz not null
);

alter table coach.app_session enable row level security;
alter table coach.login_code enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
