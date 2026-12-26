-- Recordings with every exercise (2026-12-27): a learner can turn all of them off in his profile. The column has a
-- default, so the code running when this is applied reads and writes as before.
alter table coach.learner add column sound boolean not null default true;
