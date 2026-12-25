-- Several languages for one learner (2026-12-25). coach.notebook keeps the notebook of the language he learns now
-- (coach.learner.lang); the notebooks of the others wait here, one row a language, and a row goes back to
-- coach.notebook when he returns to its language. Both changes only add, so the code running when they are applied
-- reads and writes as before.
create table coach.shelved_notebook (
  learner_id        bigint not null references coach.learner on delete cascade,
  lang              text not null,
  body              jsonb not null,                   -- as coach.notebook holds it
  codec_version     int not null,
  map_version       int not null,
  declared_level    smallint,                         -- the learner's columns that belong to one language
  last_placement_at timestamptz,
  shelved_at        timestamptz not null,
  primary key (learner_id, lang)
);
alter table coach.shelved_notebook enable row level security;

-- Of a language he then left the same day, the last learner-day whose set he finished there, which counts for his streak
-- whatever he does in the other language, and the last one he answered anything there, which is no missed day. 0: none.
alter table coach.learner
  add column course_done_day int not null default 0,
  add column course_answered_day int not null default 0;

revoke all on all tables in schema coach from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
