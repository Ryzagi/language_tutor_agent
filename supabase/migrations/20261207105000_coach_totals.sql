-- Per-theme totals that keep no learner id, so they survive "delete my data" (spec §17, §19).
create table coach.theme_total (
  theme_id        text primary key,
  first_answers   int not null default 0,
  first_right     int not null default 0,
  passes          int not null default 0,
  answers_to_pass int not null default 0,
  days_to_pass    int not null default 0
);
alter table coach.theme_total enable row level security;
revoke all on coach.theme_total from anon, authenticated, service_role;
revoke all on all sequences in schema coach from anon, authenticated, service_role;
