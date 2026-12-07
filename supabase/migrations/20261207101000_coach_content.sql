-- Content: the theme map, rule cards, exercises and the placement pool, all versioned (plan 2, Task 10).
create table coach.content_meta (
  id          boolean primary key default true check (id),
  version     int not null,        -- raised by every content load
  map_version int not null         -- raised only when the theme map changed
);
insert into coach.content_meta (version, map_version) values (0, 0);

create table coach.map_snapshot (
  map_version int primary key,
  themes      jsonb not null,
  families    jsonb not null,
  at          timestamptz not null
);

create table coach.theme (
  id            text primary key,
  lang          text not null default 'en',
  level         smallint not null,
  ord           int,                               -- null once retired
  prerequisites text[] not null default '{}',
  risk          text not null,
  title_ru      text not null,
  title_en      text not null,
  rule_card_ru  text not null,
  retired       boolean not null default false,
  unique (level, ord) deferrable initially deferred
);

create table coach.tag (
  tag      text primary key,
  family   text not null,
  theme_id text not null references coach.theme on delete cascade
);

create table coach.exercise (
  id        bigint generated always as identity primary key,
  key       text not null unique,                -- stable across reloads
  lang      text not null default 'en',
  theme_id  text not null references coach.theme,
  kind      text not null,
  interest  text not null,
  contrast  boolean not null default false,
  tags      text[] not null default '{}',        -- tags of its wrong options
  families  text[] not null default '{}',
  status    text not null default 'live',        -- 'live' or 'hidden'
  body      jsonb not null
);
create index exercise_theme on coach.exercise (theme_id) where status = 'live';

create table coach.placement_item (
  id        text primary key,
  lang      text not null default 'en',
  theme_id  text not null references coach.theme,
  level     smallint not null,
  held_back boolean not null default false,
  body      jsonb not null
);

alter table coach.content_meta enable row level security;
alter table coach.map_snapshot enable row level security;
alter table coach.theme enable row level security;
alter table coach.tag enable row level security;
alter table coach.exercise enable row level security;
alter table coach.placement_item enable row level security;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
