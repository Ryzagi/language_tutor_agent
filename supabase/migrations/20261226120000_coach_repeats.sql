-- An exercise may be sent to a learner again: a theme that ran out of new ones before he passed it brings back those he
-- did not get right (coach.store.stock). Until now the database refused a second row for one exercise. The index the
-- constraint kept is replaced by a plain one, which "was he sent this?" goes on using.
create index sent_learner_exercise on coach.sent (learner_id, exercise_id, serial desc);
alter table coach.sent drop constraint sent_learner_id_exercise_id_key;
