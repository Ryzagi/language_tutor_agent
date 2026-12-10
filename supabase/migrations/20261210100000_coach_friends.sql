-- Friends (2026-12-10): a learner invites friends with a link and sees their streaks on a weekly board.
-- name is his Telegram first name, shown to his friends; invite_code is made the first time he opens the friends
-- screen; invited_by is the learner whose link brought him into the bot. invite_rewarded says his third completed day
-- gave him and his inviter their freezes; pending_freezes are freezes so given to him that his own next transaction
-- puts in his notebook; friend_nudge_day is his learner-day on which a friend's finished day last nudged him;
-- friend_nudges is false once he turned his friends' nudges off. Each new column is nullable or has a constant
-- default, so adding it rewrites no row, and every learner stored so far keeps his values and gets friends' nudges.
alter table coach.learner
  add column name             text,
  add column invite_code      text unique,
  add column invited_by       bigint references coach.learner on delete set null,
  add column invite_rewarded  boolean not null default false,
  add column pending_freezes  smallint not null default 0,
  add column friend_nudge_day int not null default 0,
  add column friend_nudges    boolean not null default true;
create index learner_invited_by on coach.learner (invited_by) where invited_by is not null;

-- A friendship is two rows, one each way, made and removed the lower id's row first; deleting either learner deletes
-- both.
create table coach.friend (
  learner_id bigint not null references coach.learner on delete cascade,
  friend_id  bigint not null references coach.learner on delete cascade,
  since      timestamptz not null,
  primary key (learner_id, friend_id),
  constraint friend_not_self check (learner_id <> friend_id)
);
create index friend_friend on coach.friend (friend_id);

-- The weekly board counts each person's completed days since a moment, and asks whether his current day is one.
create index event_day_completed on coach.event (learner_id, at) where kind = 'day_completed';

alter table coach.friend enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
